from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.identity.types import WorkspaceContext
from artifex.matching.service import (
    GetMatchDetailQuery,
    MatchDetailResult,
    MatchNotFoundError,
    MatchingService,
)
from artifex.matching.limits import MAX_MATCH_IDENTIFIER_CHARS
from artifex.models.matching import (
    LearningPath,
    LearningPathProgressEvent,
    LearningPathScoreKind,
    LearningPathStep,
    LearningPathStepStatus,
    MatchStatus,
    Recommendation,
    RecommendationItem,
)
from artifex.recommendation.planning_engine import (
    CareerGrowthPlanningEngine,
    GrowthDimension,
    LearningPhaseType,
    RecommendationDraftItem,
)
from artifex.recommendation.limits import (
    MAX_PROGRESS_EVIDENCE_REFERENCE_CHARS,
    MAX_PROGRESS_EVIDENCE_REFERENCES,
    MAX_PROGRESS_NOTE_CHARS,
    MAX_RECOMMENDATION_ITEMS,
)
from artifex.rag.unified_retrieval import RetrievalOrchestrator, RetrievalRequest
from artifex.storage.postgres.matching import (
    LearningPathRow,
    MatchingRepository,
    RecommendationRow,
)


@dataclass(frozen=True, slots=True)
class RecommendationItemResult:
    item_id: str
    skill_id: str | None
    title: str
    priority: str
    reason: str
    evidence_ids: list[str]
    dimension: str = "technical_foundation"
    current_state: str = ""
    target_state: str = ""
    learning_topics: list[str] = field(default_factory=list)
    practice_tasks: list[str] = field(default_factory=list)
    deliverable: str = ""
    success_criteria: list[str] = field(default_factory=list)
    evidence_to_collect: list[str] = field(default_factory=list)
    related_requirement_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class RecommendationResult:
    recommendation_id: str
    match_id: str
    target_job_id: str
    overall_score: float
    summary: str
    items: list[RecommendationItemResult]
    created_at: datetime
    target_job_title: str | None = None
    positioning_summary: str = ""
    strengths: list[str] = field(default_factory=list)
    risk_flags: list[str] = field(default_factory=list)
    interview_focus: list[str] = field(default_factory=list)
    generator: str = "evidence_fallback"
    model_name: str | None = None
    generation_warning: str | None = None
    market_evidence_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class LearningPathStepResult:
    order: int
    title: str
    target_skills: list[str]
    deliverable: str
    resources: list[str] = field(default_factory=list)
    phase_type: str = "practice"
    objective: str = ""
    learning_tasks: list[str] = field(default_factory=list)
    practice_tasks: list[str] = field(default_factory=list)
    checkpoints: list[str] = field(default_factory=list)
    evidence_to_collect: list[str] = field(default_factory=list)
    related_requirement_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class LearningPathResult:
    learning_path_id: str
    match_id: str
    target_job_id: str
    steps: list[LearningPathStepResult]
    created_at: datetime
    target_job_title: str | None = None
    summary: str = ""
    starting_point: str = ""
    target_outcome: str = ""
    strengths_to_leverage: list[str] = field(default_factory=list)
    risk_flags: list[str] = field(default_factory=list)
    generator: str = "evidence_fallback"
    model_name: str | None = None
    generation_warning: str | None = None
    market_evidence_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class LearningPathProgressEventResult:
    event_id: str
    learning_path_id: str
    step_order: int
    status: str
    evidence_refs: list[str]
    note: str | None
    assessment_match_id: str | None
    assessment_score: float | None
    score_kind: str | None
    observed_at: datetime
    created_at: datetime


@dataclass(frozen=True, slots=True)
class LearningPathStepProgressResult:
    step_order: int
    status: str
    latest_event_id: str | None
    observed_at: datetime | None
    evidence_refs: list[str]


@dataclass(frozen=True, slots=True)
class LearningPathScoreObservationResult:
    match_id: str
    score: float
    score_kind: str
    observed_at: datetime


@dataclass(frozen=True, slots=True)
class LearningPathProgressResult:
    learning_path_id: str
    baseline_match_id: str
    baseline_score: float
    completion_rate: float
    completed_steps: int
    total_steps: int
    steps: list[LearningPathStepProgressResult]
    score_timeline: list[LearningPathScoreObservationResult]
    simulated_score: float | None
    simulated_score_status: str
    updated_at: datetime | None


@dataclass(frozen=True, slots=True)
class CreateRecommendationCommand:
    workspace: WorkspaceContext
    match_id: str
    target_job_id: str | None = None
    max_items: int = 5


@dataclass(frozen=True, slots=True)
class CreateLearningPathCommand:
    workspace: WorkspaceContext
    match_id: str
    target_job_id: str | None = None


@dataclass(frozen=True, slots=True)
class GetRecommendationQuery:
    workspace: WorkspaceContext
    recommendation_id: str


@dataclass(frozen=True, slots=True)
class GetLatestRecommendationQuery:
    workspace: WorkspaceContext
    match_id: str


@dataclass(frozen=True, slots=True)
class GetLearningPathQuery:
    workspace: WorkspaceContext
    learning_path_id: str


@dataclass(frozen=True, slots=True)
class CreateLearningPathProgressEventCommand:
    workspace: WorkspaceContext
    learning_path_id: str
    step_order: int
    status: str
    evidence_refs: tuple[str, ...]
    note: str | None
    assessment_match_id: str | None
    observed_at: datetime


@dataclass(frozen=True, slots=True)
class GetLearningPathProgressQuery:
    workspace: WorkspaceContext
    learning_path_id: str


@dataclass(frozen=True, slots=True)
class GetLatestLearningPathQuery:
    workspace: WorkspaceContext
    match_id: str


class TargetJobMismatchError(ValueError):
    def __init__(self, requested_job_id: str, actual_job_id: str) -> None:
        super().__init__(
            f"目标岗位 {requested_job_id} 与匹配记录岗位 {actual_job_id} 不一致"
        )
        self.requested_job_id = requested_job_id
        self.actual_job_id = actual_job_id


class LearningPathNotFoundError(LookupError):
    pass


class LearningPathStepNotFoundError(LookupError):
    pass


class LearningPathProgressValidationError(ValueError):
    pass


class AssessmentMatchInvalidError(ValueError):
    pass


class RecommendationValidationError(ValueError):
    pass


def _validate_identifier(
    value: str | None,
    *,
    field_name: str,
    error_type: type[ValueError] = RecommendationValidationError,
) -> None:
    if value is None:
        return
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value.strip()) > MAX_MATCH_IDENTIFIER_CHARS
    ):
        raise error_type(
            f"{field_name} 必须为 1-{MAX_MATCH_IDENTIFIER_CHARS} 个字符"
        )


def _validate_optional_range(
    value: int | None,
    *,
    field_name: str,
    minimum: int,
    maximum: int,
) -> None:
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise RecommendationValidationError(
            f"{field_name} 必须在 {minimum}-{maximum} 之间"
        )


def _metadata_strings(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _target_job_title(match: MatchDetailResult) -> str | None:
    report = match.evidence_report or {}
    profile = report.get("job_profile")
    if isinstance(profile, dict) and isinstance(profile.get("job_title"), str):
        return profile["job_title"]
    return None


_LEGACY_PHASE_TYPE_BY_DIMENSION = {
    GrowthDimension.TECHNICAL_FOUNDATION: LearningPhaseType.FOUNDATION,
    GrowthDimension.HANDS_ON_DELIVERY: LearningPhaseType.PRACTICE,
    GrowthDimension.DOMAIN_CONTEXT: LearningPhaseType.INTEGRATION,
    GrowthDimension.EVIDENCE_STRENGTH: LearningPhaseType.VALIDATION,
    GrowthDimension.INTERVIEW_READINESS: LearningPhaseType.PRESENTATION,
    GrowthDimension.CAREER_POSITIONING: LearningPhaseType.PRESENTATION,
}


def _grounding_ids(values: tuple[dict[str, Any], ...]) -> list[str]:
    identifiers: list[str] = []
    for value in values:
        if value.get("retriever") == "evidence" and isinstance(
            value.get("hit_id"), str
        ):
            identifiers.append(str(value["hit_id"]))
        evidence_ids = value.get("evidence_ids")
        if isinstance(evidence_ids, (list, tuple)):
            identifiers.extend(
                item for item in evidence_ids if isinstance(item, str) and item
            )
    return list(dict.fromkeys(identifiers))


def _provenance_evidence_ids(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(item for item in value if isinstance(item, str) and item)


class RecommendationService:
    def __init__(
        self,
        matching_repository: MatchingRepository,
        matching_service: MatchingService,
        planning_engine: CareerGrowthPlanningEngine | None = None,
        retrieval_orchestrator: RetrievalOrchestrator | None = None,
        session: AsyncSession | None = None,
        *,
        rag_enabled: bool = False,
        rag_top_k: int = 5,
    ) -> None:
        self._matching_repository = matching_repository
        self._matching_service = matching_service
        self._planning_engine = planning_engine or CareerGrowthPlanningEngine()
        self._retrieval_orchestrator = retrieval_orchestrator
        self._session = session
        self._rag_enabled = rag_enabled
        self._rag_top_k = rag_top_k

    async def _release_read_transaction(self) -> None:
        if self._session is not None:
            await self._session.rollback()

    async def _retrieve_market_grounding(
        self,
        match: MatchDetailResult,
        *,
        workspace_id: str,
    ) -> tuple[dict[str, Any], ...]:
        if not self._rag_enabled or self._retrieval_orchestrator is None:
            return ()
        terms = [
            *(
                [title]
                if (title := _target_job_title(match)) is not None
                else []
            ),
            *(item.skill_name for item in match.missing_skills[:6]),
            *(
                str(value)
                for value in (match.evidence_report or {}).get("critical_gaps", [])[:4]
                if isinstance(value, str)
            ),
        ]
        # Explicit intent terms select evidence plus the bounded, PostgreSQL-
        # validated 1-2 hop graph route. The graph is context only; it never
        # becomes candidate evidence or a matching-score authority.
        query = " ".join(
            dict.fromkeys(
                [
                    *(value.strip() for value in terms if value.strip()),
                    "证据",
                    "相关技能路径",
                ]
            )
        )
        if not query:
            return ()
        try:
            bundle = await self._retrieval_orchestrator.retrieve(
                RetrievalRequest(
                    query=query,
                    workspace_id=workspace_id,
                    top_k=self._rag_top_k,
                )
            )
        except Exception as error:
            logger.warning(
                "Recommendation RAG unavailable; preserving evidence-only plan: {}",
                type(error).__name__,
            )
            return ()
        selected = [
            *bundle.evidence_results[: self._rag_top_k],
            *getattr(bundle, "graph_results", ())[:1],
        ]
        return tuple(
            {
                "hit_id": item.result_id,
                "title": item.title,
                "content": item.content,
                "source_url": item.provenance.get("source_url"),
                "version_id": item.version_id,
                "retriever": item.retriever_type.value,
                "evidence_ids": _provenance_evidence_ids(
                    item.provenance.get("evidence_ids")
                ),
            }
            for item in selected
        )

    async def create_recommendations(
        self, command: CreateRecommendationCommand
    ) -> RecommendationResult:
        _validate_identifier(command.match_id, field_name="match_id")
        _validate_identifier(command.target_job_id, field_name="target_job_id")
        _validate_optional_range(
            command.max_items,
            field_name="max_items",
            minimum=1,
            maximum=MAX_RECOMMENDATION_ITEMS,
        )
        match = await self._require_succeeded_match(command.workspace, command.match_id)
        self._validate_target_job(command.target_job_id, match.target_job_id)
        await self._release_read_transaction()
        grounding = await self._retrieve_market_grounding(
            match,
            workspace_id=command.workspace.workspace_id,
        )
        if self._rag_enabled and self._retrieval_orchestrator is not None:
            await self._release_read_transaction()
        generated = await self._planning_engine.create_development_plan(
            match,
            max_items=command.max_items,
            market_grounding=grounding,
        )
        current_match = await self._require_succeeded_match(
            command.workspace,
            command.match_id,
        )
        if current_match.target_job_id != match.target_job_id:
            raise TargetJobMismatchError(
                match.target_job_id,
                current_match.target_job_id,
            )
        market_evidence_ids = _grounding_ids(grounding)

        recommendation_id = f"rec_{uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        skills = {
            item.skill_name: item
            for item in [*match.missing_skills, *match.matched_skills]
        }
        assessments = {
            item["requirement_id"]: item
            for item in (match.evidence_report or {}).get("assessments", [])
            if isinstance(item, dict) and isinstance(item.get("requirement_id"), str)
        }
        items: list[RecommendationItemResult] = []
        db_items: list[RecommendationItem] = []

        for index, draft in enumerate(generated.draft.items[: command.max_items]):
            skill = skills.get(draft.skill_name) if draft.skill_name else None
            item_id = f"rec_item_{uuid4().hex[:10]}"
            evidence_ids = list(
                dict.fromkeys(
                    evidence_id
                    for requirement_id in draft.requirement_ids
                    for evidence_id in assessments.get(requirement_id, {}).get(
                        "evidence_segment_ids", []
                    )
                    if isinstance(evidence_id, str)
                )
            )
            details: dict[str, Any] = {
                "dimension": draft.dimension.value,
                "current_state": draft.current_state,
                "target_state": draft.target_state,
                "learning_topics": list(draft.learning_topics),
                "practice_tasks": list(draft.practice_tasks),
                "deliverable": draft.deliverable,
                "success_criteria": list(draft.success_criteria),
                "evidence_to_collect": list(draft.evidence_to_collect),
                "related_requirement_ids": list(draft.requirement_ids),
            }
            items.append(
                RecommendationItemResult(
                    item_id=item_id,
                    skill_id=skill.skill_id if skill is not None else None,
                    title=draft.title,
                    priority=draft.priority,
                    reason=draft.reason,
                    evidence_ids=evidence_ids,
                    **details,
                )
            )
            importance = (
                float(getattr(skill, "importance", 0.0))
                if skill is not None
                else {"high": 0.9, "medium": 0.6, "low": 0.3}[draft.priority]
            )
            db_items.append(
                RecommendationItem(
                    workspace_id=command.workspace.workspace_id,
                    recommendation_item_id=item_id,
                    recommendation_id=recommendation_id,
                    match_id=command.match_id,
                    skill_id=skill.skill_id if skill is not None else None,
                    title=draft.title,
                    priority=draft.priority,
                    reason=draft.reason,
                    evidence_ids=evidence_ids,
                    suggested_actions=list(draft.practice_tasks),
                    planning_details=details,
                    score=Decimal(str(importance)),
                    sort_order=index,
                )
            )

        metadata: dict[str, Any] = {
            "target_job_title": _target_job_title(match),
            "summary": generated.draft.summary,
            "positioning_summary": generated.draft.positioning_summary,
            "strengths": list(generated.draft.strengths),
            "risk_flags": list(generated.draft.risk_flags),
            "interview_focus": list(generated.draft.interview_focus),
            "generator": generated.generator,
            "model_name": generated.model_name,
            "prompt_version": generated.prompt_version,
            "generation_warning": generated.warning,
            "market_evidence_ids": market_evidence_ids,
        }
        self._matching_repository.add_recommendation(
            Recommendation(
                workspace_id=command.workspace.workspace_id,
                recommendation_id=recommendation_id,
                match_id=command.match_id,
                planning_metadata=metadata,
                created_at=now,
            )
        )
        self._matching_repository.add_recommendation_items(db_items)
        await self._matching_repository.flush()

        return RecommendationResult(
            recommendation_id=recommendation_id,
            match_id=command.match_id,
            target_job_id=match.target_job_id,
            overall_score=match.overall_score,
            summary=generated.draft.summary,
            items=items,
            created_at=now,
            target_job_title=_target_job_title(match),
            positioning_summary=generated.draft.positioning_summary,
            strengths=list(generated.draft.strengths),
            risk_flags=list(generated.draft.risk_flags),
            interview_focus=list(generated.draft.interview_focus),
            generator=generated.generator,
            model_name=generated.model_name,
            generation_warning=generated.warning,
            market_evidence_ids=market_evidence_ids,
        )

    async def get_recommendation(
        self, query: GetRecommendationQuery
    ) -> RecommendationResult | None:
        _validate_identifier(query.recommendation_id, field_name="recommendation_id")
        row = await self._matching_repository.get_recommendation_by_id(
            query.recommendation_id,
            workspace_id=query.workspace.workspace_id,
        )
        if row is None:
            return None
        return await self._restore_recommendation(query.workspace, row)

    async def get_latest_recommendation(
        self, query: GetLatestRecommendationQuery
    ) -> RecommendationResult | None:
        _validate_identifier(query.match_id, field_name="match_id")
        row = await self._matching_repository.get_latest_recommendation_by_match(
            query.match_id,
            workspace_id=query.workspace.workspace_id,
        )
        if row is None:
            return None
        return await self._restore_recommendation(query.workspace, row)

    async def _restore_recommendation(
        self, workspace: WorkspaceContext, row: RecommendationRow
    ) -> RecommendationResult | None:
        match = await self._matching_service.get_match_detail(
            GetMatchDetailQuery(workspace=workspace, match_id=row.match_id)
        )
        if match is None:
            return None

        items = []
        for item in row.items:
            details = dict(getattr(item, "planning_details", None) or {})
            items.append(
                RecommendationItemResult(
                    item_id=item.recommendation_item_id,
                    skill_id=item.skill_id,
                    title=item.title,
                    priority=item.priority,
                    reason=item.reason,
                    evidence_ids=list(item.evidence_ids or []),
                    dimension=str(details.get("dimension", "technical_foundation")),
                    current_state=str(details.get("current_state", "")),
                    target_state=str(details.get("target_state", "")),
                    learning_topics=_metadata_strings(details.get("learning_topics")),
                    practice_tasks=(
                        _metadata_strings(details.get("practice_tasks"))
                        or list(item.suggested_actions or [])
                    ),
                    deliverable=str(details.get("deliverable", "")),
                    success_criteria=_metadata_strings(details.get("success_criteria")),
                    evidence_to_collect=_metadata_strings(
                        details.get("evidence_to_collect")
                    ),
                    related_requirement_ids=_metadata_strings(
                        details.get("related_requirement_ids")
                    ),
                )
            )

        metadata = dict(row.planning_metadata or {})
        high_count = sum(1 for item in items if item.priority == "high")
        summary = str(
            metadata.get("summary")
            or f"根据匹配分析，岗位证据覆盖为{match.overall_score:.0%}，"
            f"建议优先处理{high_count}项核心风险。"
        )
        return RecommendationResult(
            recommendation_id=row.recommendation_id,
            match_id=row.match_id,
            target_job_id=match.target_job_id,
            overall_score=match.overall_score,
            summary=summary,
            items=items,
            created_at=row.created_at,
            target_job_title=str(metadata["target_job_title"])
            if isinstance(metadata.get("target_job_title"), str)
            else _target_job_title(match),
            positioning_summary=str(metadata.get("positioning_summary", "")),
            strengths=_metadata_strings(metadata.get("strengths")),
            risk_flags=_metadata_strings(metadata.get("risk_flags")),
            interview_focus=_metadata_strings(metadata.get("interview_focus")),
            generator=str(metadata.get("generator", "evidence_fallback")),
            model_name=metadata.get("model_name")
            if isinstance(metadata.get("model_name"), str)
            else None,
            generation_warning=metadata.get("generation_warning")
            if isinstance(metadata.get("generation_warning"), str)
            else None,
            market_evidence_ids=_metadata_strings(
                metadata.get("market_evidence_ids")
            ),
        )

    async def create_learning_path(
        self, command: CreateLearningPathCommand
    ) -> LearningPathResult:
        _validate_identifier(command.match_id, field_name="match_id")
        _validate_identifier(command.target_job_id, field_name="target_job_id")
        match = await self._require_succeeded_match(command.workspace, command.match_id)
        self._validate_target_job(command.target_job_id, match.target_job_id)
        await self._release_read_transaction()
        grounding = await self._retrieve_market_grounding(
            match,
            workspace_id=command.workspace.workspace_id,
        )
        if self._rag_enabled and self._retrieval_orchestrator is not None:
            await self._release_read_transaction()
        generated = await self._planning_engine.create_development_plan(
            match,
            max_items=5,
            market_grounding=grounding,
        )
        current_match = await self._require_succeeded_match(
            command.workspace,
            command.match_id,
        )
        if current_match.target_job_id != match.target_job_id:
            raise TargetJobMismatchError(
                match.target_job_id,
                current_match.target_job_id,
            )
        market_evidence_ids = _grounding_ids(grounding)

        learning_path_id = f"path_{uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        steps: list[LearningPathStepResult] = []
        db_steps: list[LearningPathStep] = []

        for index, item in enumerate(generated.draft.items):
            details = self._legacy_path_details(item)
            step_order = index + 1
            target_skills = [item.skill_name] if item.skill_name is not None else []
            steps.append(
                LearningPathStepResult(
                    order=step_order,
                    title=item.title,
                    target_skills=target_skills,
                    deliverable=item.deliverable,
                    resources=[],
                    **details,
                )
            )
            db_steps.append(
                LearningPathStep(
                    workspace_id=command.workspace.workspace_id,
                    learning_path_step_id=f"step_{uuid4().hex[:10]}",
                    learning_path_id=learning_path_id,
                    match_id=command.match_id,
                    step_order=step_order,
                    title=item.title,
                    target_skills=target_skills,
                    deliverable=item.deliverable,
                    resources=[],
                    planning_details=details,
                )
            )

        starting_point = (
            generated.draft.strengths[0]
            if generated.draft.strengths
            else "现有材料未证明可直接覆盖目标岗位的核心交付。"
        )
        metadata: dict[str, Any] = {
            "target_job_title": _target_job_title(match),
            "summary": generated.draft.summary,
            "starting_point": starting_point,
            "target_outcome": generated.draft.positioning_summary,
            "strengths_to_leverage": list(generated.draft.strengths),
            "risk_flags": list(generated.draft.risk_flags),
            "generator": generated.generator,
            "model_name": generated.model_name,
            "prompt_version": generated.prompt_version,
            "generation_warning": generated.warning,
            "market_evidence_ids": market_evidence_ids,
        }
        self._matching_repository.add_learning_path(
            LearningPath(
                workspace_id=command.workspace.workspace_id,
                learning_path_id=learning_path_id,
                match_id=command.match_id,
                planning_metadata=metadata,
                created_at=now,
            )
        )
        self._matching_repository.add_learning_path_steps(db_steps)
        await self._matching_repository.flush()

        return LearningPathResult(
            learning_path_id=learning_path_id,
            match_id=command.match_id,
            target_job_id=match.target_job_id,
            steps=steps,
            created_at=now,
            target_job_title=_target_job_title(match),
            summary=generated.draft.summary,
            starting_point=starting_point,
            target_outcome=generated.draft.positioning_summary,
            strengths_to_leverage=list(generated.draft.strengths),
            risk_flags=list(generated.draft.risk_flags),
            generator=generated.generator,
            model_name=generated.model_name,
            generation_warning=generated.warning,
            market_evidence_ids=market_evidence_ids,
        )

    async def get_learning_path(
        self, query: GetLearningPathQuery
    ) -> LearningPathResult | None:
        _validate_identifier(query.learning_path_id, field_name="learning_path_id")
        row = await self._matching_repository.get_learning_path_by_id(
            query.learning_path_id,
            workspace_id=query.workspace.workspace_id,
        )
        if row is None:
            return None
        return await self._restore_learning_path(query.workspace, row)

    async def get_latest_learning_path(
        self, query: GetLatestLearningPathQuery
    ) -> LearningPathResult | None:
        _validate_identifier(query.match_id, field_name="match_id")
        row = await self._matching_repository.get_latest_learning_path_by_match(
            query.match_id,
            workspace_id=query.workspace.workspace_id,
        )
        if row is None:
            return None
        return await self._restore_learning_path(query.workspace, row)

    async def _restore_learning_path(
        self, workspace: WorkspaceContext, row: LearningPathRow
    ) -> LearningPathResult | None:
        match = await self._matching_service.get_match_detail(
            GetMatchDetailQuery(workspace=workspace, match_id=row.match_id)
        )
        if match is None:
            return None

        steps: list[LearningPathStepResult] = []
        for step in row.steps:
            details = dict(getattr(step, "planning_details", None) or {})
            steps.append(
                LearningPathStepResult(
                    order=step.step_order,
                    title=step.title,
                    target_skills=list(step.target_skills or []),
                    deliverable=step.deliverable,
                    resources=list(step.resources or []),
                    phase_type=str(details.get("phase_type", "practice")),
                    objective=str(details.get("objective", "")),
                    learning_tasks=_metadata_strings(details.get("learning_tasks")),
                    practice_tasks=_metadata_strings(details.get("practice_tasks")),
                    checkpoints=_metadata_strings(details.get("checkpoints")),
                    evidence_to_collect=_metadata_strings(
                        details.get("evidence_to_collect")
                    ),
                    related_requirement_ids=_metadata_strings(
                        details.get("related_requirement_ids")
                    ),
                )
            )

        metadata = dict(row.planning_metadata or {})
        return LearningPathResult(
            learning_path_id=row.learning_path_id,
            match_id=row.match_id,
            target_job_id=match.target_job_id,
            steps=steps,
            created_at=row.created_at,
            target_job_title=str(metadata["target_job_title"])
            if isinstance(metadata.get("target_job_title"), str)
            else _target_job_title(match),
            summary=str(metadata.get("summary", "")),
            starting_point=str(metadata.get("starting_point", "")),
            target_outcome=str(metadata.get("target_outcome", "")),
            strengths_to_leverage=_metadata_strings(
                metadata.get("strengths_to_leverage")
            ),
            risk_flags=_metadata_strings(metadata.get("risk_flags")),
            generator=str(metadata.get("generator", "evidence_fallback")),
            model_name=metadata.get("model_name")
            if isinstance(metadata.get("model_name"), str)
            else None,
            generation_warning=metadata.get("generation_warning")
            if isinstance(metadata.get("generation_warning"), str)
            else None,
            market_evidence_ids=_metadata_strings(
                metadata.get("market_evidence_ids")
            ),
        )

    async def create_learning_path_progress_event(
        self,
        command: CreateLearningPathProgressEventCommand,
    ) -> LearningPathProgressEventResult:
        _validate_identifier(
            command.learning_path_id,
            field_name="learning_path_id",
            error_type=LearningPathProgressValidationError,
        )
        _validate_identifier(
            command.assessment_match_id,
            field_name="assessment_match_id",
            error_type=LearningPathProgressValidationError,
        )
        if (
            isinstance(command.step_order, bool)
            or not isinstance(command.step_order, int)
            or command.step_order < 1
        ):
            raise LearningPathProgressValidationError("step_order 必须大于等于 1")
        if len(command.evidence_refs) > MAX_PROGRESS_EVIDENCE_REFERENCES:
            raise LearningPathProgressValidationError(
                f"evidence_refs 最多允许 {MAX_PROGRESS_EVIDENCE_REFERENCES} 项"
            )
        if any(
            not isinstance(reference, str)
            or not reference.strip()
            or len(reference.strip()) > MAX_PROGRESS_EVIDENCE_REFERENCE_CHARS
            for reference in command.evidence_refs
        ):
            raise LearningPathProgressValidationError(
                "evidence_refs 每项必须为 1-"
                f"{MAX_PROGRESS_EVIDENCE_REFERENCE_CHARS} 个字符"
            )
        if command.note is not None and (
            not isinstance(command.note, str)
            or len(command.note) > MAX_PROGRESS_NOTE_CHARS
        ):
            raise LearningPathProgressValidationError(
                f"note 最多允许 {MAX_PROGRESS_NOTE_CHARS} 个字符"
            )
        path = await self._matching_repository.get_learning_path_by_id(
            command.learning_path_id,
            workspace_id=command.workspace.workspace_id,
        )
        if path is None:
            raise LearningPathNotFoundError(command.learning_path_id)
        if command.step_order not in {step.step_order for step in path.steps}:
            raise LearningPathStepNotFoundError(str(command.step_order))
        try:
            LearningPathStepStatus(command.status)
        except ValueError as exc:
            raise LearningPathProgressValidationError("未知的学习步骤状态") from exc
        if len(set(command.evidence_refs)) != len(command.evidence_refs):
            raise LearningPathProgressValidationError("evidence_refs 不能重复")
        if command.observed_at.utcoffset() is None:
            raise LearningPathProgressValidationError("observed_at 必须包含时区")

        now = datetime.now(timezone.utc)
        if command.observed_at > now + timedelta(minutes=5):
            raise LearningPathProgressValidationError("observed_at 不能位于未来")
        if command.observed_at < path.created_at:
            raise LearningPathProgressValidationError(
                "observed_at 不能早于学习路径创建时间"
            )

        baseline_match = await self._matching_repository.get_match_by_id(
            path.match_id,
            workspace_id=command.workspace.workspace_id,
        )
        if baseline_match is None:
            raise LearningPathNotFoundError(command.learning_path_id)

        assessment_match = None
        if command.assessment_match_id is not None:
            assessment_match = await self._matching_repository.get_match_by_id(
                command.assessment_match_id,
                workspace_id=command.workspace.workspace_id,
            )
            if (
                assessment_match is None
                or assessment_match.status != MatchStatus.SUCCEEDED.value
                or assessment_match.overall_score is None
                or assessment_match.target_job_id != baseline_match.target_job_id
                or assessment_match.match_id == baseline_match.match_id
                or assessment_match.created_at < path.created_at
                or assessment_match.created_at > command.observed_at
            ):
                raise AssessmentMatchInvalidError(
                    "复评 Match 必须属于同一 Workspace、同一目标岗位，"
                    "在学习路径创建后且进度事件观察时间前成功完成"
                )

        event = LearningPathProgressEvent(
            workspace_id=command.workspace.workspace_id,
            event_id=f"path_event_{uuid4().hex[:16]}",
            learning_path_id=command.learning_path_id,
            step_order=command.step_order,
            status=command.status,
            evidence_refs=list(command.evidence_refs),
            note=command.note,
            assessment_match_id=command.assessment_match_id,
            observed_at=command.observed_at,
            created_at=now,
        )
        self._matching_repository.add_learning_path_progress_event(event)
        await self._matching_repository.flush()
        return LearningPathProgressEventResult(
            event_id=event.event_id,
            learning_path_id=event.learning_path_id,
            step_order=event.step_order,
            status=event.status,
            evidence_refs=list(event.evidence_refs),
            note=event.note,
            assessment_match_id=event.assessment_match_id,
            assessment_score=(
                float(assessment_match.overall_score)
                if assessment_match is not None
                and assessment_match.overall_score is not None
                else None
            ),
            score_kind=(
                LearningPathScoreKind.ACTUAL.value
                if assessment_match is not None
                else None
            ),
            observed_at=event.observed_at,
            created_at=event.created_at,
        )

    async def get_learning_path_progress(
        self,
        query: GetLearningPathProgressQuery,
    ) -> LearningPathProgressResult:
        _validate_identifier(query.learning_path_id, field_name="learning_path_id")
        path = await self._matching_repository.get_learning_path_by_id(
            query.learning_path_id,
            workspace_id=query.workspace.workspace_id,
        )
        if path is None:
            raise LearningPathNotFoundError(query.learning_path_id)
        baseline_match = await self._matching_repository.get_match_by_id(
            path.match_id,
            workspace_id=query.workspace.workspace_id,
        )
        if (
            baseline_match is None
            or baseline_match.status != MatchStatus.SUCCEEDED.value
            or baseline_match.overall_score is None
        ):
            raise LearningPathNotFoundError(query.learning_path_id)

        event_rows = await self._matching_repository.list_learning_path_progress_events(
            workspace_id=query.workspace.workspace_id,
            learning_path_id=query.learning_path_id,
        )
        latest_by_step = {}
        for event_row in event_rows:
            latest_by_step[event_row.event.step_order] = event_row.event

        steps = []
        for step in sorted(path.steps, key=lambda item: item.step_order):
            event = latest_by_step.get(step.step_order)
            steps.append(
                LearningPathStepProgressResult(
                    step_order=step.step_order,
                    status=(
                        event.status
                        if event is not None
                        else LearningPathStepStatus.NOT_STARTED.value
                    ),
                    latest_event_id=event.event_id if event is not None else None,
                    observed_at=event.observed_at if event is not None else None,
                    evidence_refs=(
                        list(event.evidence_refs) if event is not None else []
                    ),
                )
            )

        completed_steps = sum(
            1 for step in steps if step.status == LearningPathStepStatus.COMPLETED.value
        )
        total_steps = len(steps)
        completion_rate = completed_steps / total_steps if total_steps else 0.0

        observations = {
            baseline_match.match_id: LearningPathScoreObservationResult(
                match_id=baseline_match.match_id,
                score=float(baseline_match.overall_score),
                score_kind=LearningPathScoreKind.ACTUAL.value,
                observed_at=baseline_match.created_at,
            )
        }
        for event_row in event_rows:
            match = event_row.assessment_match
            if (
                match is None
                or match.status != MatchStatus.SUCCEEDED.value
                or match.overall_score is None
            ):
                continue
            observations.setdefault(
                match.match_id,
                LearningPathScoreObservationResult(
                    match_id=match.match_id,
                    score=float(match.overall_score),
                    score_kind=LearningPathScoreKind.ACTUAL.value,
                    observed_at=event_row.event.observed_at,
                ),
            )

        score_timeline = sorted(
            observations.values(),
            key=lambda item: (item.observed_at, item.match_id),
        )
        updated_at = max(
            (event_row.event.created_at for event_row in event_rows),
            default=None,
        )
        return LearningPathProgressResult(
            learning_path_id=path.learning_path_id,
            baseline_match_id=baseline_match.match_id,
            baseline_score=float(baseline_match.overall_score),
            completion_rate=completion_rate,
            completed_steps=completed_steps,
            total_steps=total_steps,
            steps=steps,
            score_timeline=score_timeline,
            simulated_score=None,
            simulated_score_status="unavailable",
            updated_at=updated_at,
        )

    async def _require_succeeded_match(
        self, workspace: WorkspaceContext, match_id: str
    ) -> MatchDetailResult:
        match = await self._matching_service.get_match_detail(
            GetMatchDetailQuery(workspace=workspace, match_id=match_id)
        )
        if match is None or match.status != MatchStatus.SUCCEEDED.value:
            raise MatchNotFoundError(match_id)
        return match

    @staticmethod
    def _legacy_path_details(item: RecommendationDraftItem) -> dict[str, Any]:
        return {
            "phase_type": _LEGACY_PHASE_TYPE_BY_DIMENSION[item.dimension].value,
            "objective": item.target_state,
            "learning_tasks": list(item.learning_topics),
            "practice_tasks": list(item.practice_tasks),
            "checkpoints": list(item.success_criteria),
            "evidence_to_collect": list(item.evidence_to_collect),
            "related_requirement_ids": list(item.requirement_ids),
        }

    @staticmethod
    def _validate_target_job(
        requested_job_id: str | None,
        actual_job_id: str,
    ) -> None:
        if requested_job_id is not None and requested_job_id != actual_job_id:
            raise TargetJobMismatchError(requested_job_id, actual_job_id)

__all__ = [
    "AssessmentMatchInvalidError",
    "CreateLearningPathCommand",
    "CreateLearningPathProgressEventCommand",
    "CreateRecommendationCommand",
    "GetLatestLearningPathQuery",
    "GetLatestRecommendationQuery",
    "GetLearningPathQuery",
    "GetLearningPathProgressQuery",
    "GetRecommendationQuery",
    "LearningPathResult",
    "LearningPathNotFoundError",
    "LearningPathProgressEventResult",
    "LearningPathProgressResult",
    "LearningPathProgressValidationError",
    "LearningPathScoreObservationResult",
    "LearningPathStepResult",
    "LearningPathStepNotFoundError",
    "LearningPathStepProgressResult",
    "RecommendationItemResult",
    "RecommendationResult",
    "RecommendationService",
    "RecommendationValidationError",
    "TargetJobMismatchError",
]
