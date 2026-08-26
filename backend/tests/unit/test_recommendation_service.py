from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from artifex.api.routers.recommendations import (
    create_learning_path,
    create_recommendation,
)
from artifex.api.schemas.matching import (
    CreateLearningPathRequest,
    CreateRecommendationRequest,
)
from artifex.identity.permissions import WorkspaceRole
from artifex.identity.types import WorkspaceContext
from artifex.matching.service import MatchDetailResult, MatchingService
from artifex.models.matching import (
    LearningPathProgressEvent,
    LearningPathStep,
    MatchResult,
    MatchStatus,
)
from artifex.recommendation.service import (
    AssessmentMatchInvalidError,
    CreateLearningPathCommand,
    CreateLearningPathProgressEventCommand,
    CreateRecommendationCommand,
    GetLearningPathQuery,
    GetLearningPathProgressQuery,
    GetRecommendationQuery,
    RecommendationService,
    RecommendationValidationError,
    TargetJobMismatchError,
)
from artifex.recommendation.limits import (
    MAX_LEARNING_PATH_WEEKS,
    MAX_PROGRESS_EVIDENCE_REFERENCES,
    MAX_RECOMMENDATION_ITEMS,
)
from artifex.matching.limits import MAX_MATCH_IDENTIFIER_CHARS
from artifex.storage.postgres.matching import (
    LearningPathProgressEventRow,
    LearningPathRow,
    RecommendationRow,
)


NOW = datetime(2026, 8, 19, 10, 0, tzinfo=UTC)


def make_workspace() -> WorkspaceContext:
    return WorkspaceContext(
        workspace_id="ws_a",
        organization_id="org_1",
        role=WorkspaceRole.OWNER,
        reviewer_can_run_agent=True,
    )


def make_match_result() -> MatchDetailResult:
    return MatchDetailResult(
        match_id="match_1",
        target_job_id="job_1",
        resume_id=None,
        candidate_name="张三",
        overall_score=1.0,
        dimension_scores={
            "required_skills": 1.0,
            "preferred_skills": 1.0,
            "project_experience": 1.0,
            "domain_experience": 1.0,
        },
        matched_skills=[],
        missing_skills=[],
        advantage_skills=[],
        status=MatchStatus.SUCCEEDED.value,
        error_message=None,
        match_level="excellent",
        created_at=NOW,
        updated_at=NOW,
    )


def make_service() -> tuple[RecommendationService, MagicMock, MagicMock]:
    repository = MagicMock()
    repository.flush = AsyncMock()
    matching_service = MagicMock(spec=MatchingService)
    matching_service.get_match_detail = AsyncMock(return_value=make_match_result())
    return (
        RecommendationService(repository, matching_service),
        repository,
        matching_service,
    )


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        (
            CreateRecommendationRequest,
            {"match_id": "m" * (MAX_MATCH_IDENTIFIER_CHARS + 1)},
        ),
        (
            CreateRecommendationRequest,
            {"match_id": "match_1", "max_items": MAX_RECOMMENDATION_ITEMS + 1},
        ),
        (
            CreateLearningPathRequest,
            {
                "match_id": "match_1",
                "time_budget_weeks": MAX_LEARNING_PATH_WEEKS + 1,
            },
        ),
    ],
)
def test_growth_request_models_reject_oversized_inputs(model, payload) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(payload)


@pytest.mark.parametrize(
    "command",
    [
        CreateRecommendationCommand(
            workspace=make_workspace(),
            match_id="m" * (MAX_MATCH_IDENTIFIER_CHARS + 1),
        ),
        CreateRecommendationCommand(
            workspace=make_workspace(),
            match_id="match_1",
            max_items=MAX_RECOMMENDATION_ITEMS + 1,
        ),
        CreateLearningPathCommand(
            workspace=make_workspace(),
            match_id="match_1",
            time_budget_weeks=MAX_LEARNING_PATH_WEEKS + 1,
        ),
    ],
)
def test_growth_service_rejects_invalid_commands_before_reads(command) -> None:
    service, repository, matching_service = make_service()

    with pytest.raises(RecommendationValidationError):
        if isinstance(command, CreateRecommendationCommand):
            asyncio.run(service.create_recommendations(command))
        else:
            asyncio.run(service.create_learning_path(command))

    matching_service.get_match_detail.assert_not_awaited()
    repository.add_recommendation.assert_not_called()
    repository.add_learning_path.assert_not_called()


def test_progress_service_rejects_oversized_evidence_before_reads() -> None:
    service, repository, _ = make_service()

    with pytest.raises(ValueError, match="evidence_refs"):
        asyncio.run(
            service.create_learning_path_progress_event(
                CreateLearningPathProgressEventCommand(
                    workspace=make_workspace(),
                    learning_path_id="path_1",
                    step_order=1,
                    status="completed",
                    evidence_refs=tuple(
                        f"evidence_{index}"
                        for index in range(MAX_PROGRESS_EVIDENCE_REFERENCES + 1)
                    ),
                    note=None,
                    assessment_match_id=None,
                    observed_at=NOW,
                )
            )
        )

    repository.get_learning_path_by_id.assert_not_called()


def test_create_recommendation_persists_aggregate_when_items_are_empty() -> None:
    service, repository, _ = make_service()

    result = asyncio.run(
        service.create_recommendations(
            CreateRecommendationCommand(
                workspace=make_workspace(),
                match_id="match_1",
            )
        )
    )

    assert result.items == []
    aggregate = repository.add_recommendation.call_args.args[0]
    assert aggregate.recommendation_id == result.recommendation_id
    assert aggregate.match_id == "match_1"
    repository.add_recommendation_items.assert_called_once_with([])


@pytest.mark.parametrize("artifact", ["recommendation", "learning_path"])
def test_generation_releases_match_read_transaction(artifact: str) -> None:
    repository = MagicMock()
    repository.flush = AsyncMock()
    matching_service = MagicMock(spec=MatchingService)
    matching_service.get_match_detail = AsyncMock(return_value=make_match_result())
    session = SimpleNamespace(rollback=AsyncMock())
    service = RecommendationService(
        repository,
        matching_service,
        session=session,
    )

    if artifact == "recommendation":
        asyncio.run(
            service.create_recommendations(
                CreateRecommendationCommand(workspace=make_workspace(), match_id="match_1")
            )
        )
    else:
        asyncio.run(
            service.create_learning_path(
                CreateLearningPathCommand(workspace=make_workspace(), match_id="match_1")
            )
        )

    session.rollback.assert_awaited_once_with()


@pytest.mark.parametrize("artifact", ["recommendation", "learning_path"])
def test_create_artifact_rejects_target_job_mismatch(artifact: str) -> None:
    service, repository, _ = make_service()

    with pytest.raises(TargetJobMismatchError, match="job_other"):
        if artifact == "recommendation":
            asyncio.run(
                service.create_recommendations(
                    CreateRecommendationCommand(
                        workspace=make_workspace(),
                        match_id="match_1",
                        target_job_id="job_other",
                    )
                )
            )
        else:
            asyncio.run(
                service.create_learning_path(
                    CreateLearningPathCommand(
                        workspace=make_workspace(),
                        match_id="match_1",
                        target_job_id="job_other",
                    )
                )
            )

    repository.add_recommendation.assert_not_called()
    repository.add_learning_path.assert_not_called()


def test_create_learning_path_persists_requested_budget() -> None:
    service, repository, _ = make_service()

    result = asyncio.run(
        service.create_learning_path(
            CreateLearningPathCommand(
                workspace=make_workspace(),
                match_id="match_1",
                time_budget_weeks=1,
                weekly_hours=12,
            )
        )
    )

    aggregate = repository.add_learning_path.call_args.args[0]
    assert aggregate.requested_time_budget_weeks == 1
    assert aggregate.total_weeks == 1
    assert aggregate.weekly_hours == 12
    assert sum(step.estimated_weeks for step in result.steps) == 1
    assert all(step.weekly_hours == 12 for step in result.steps)
    assert result.requested_time_budget_weeks == 1
    assert result.total_weeks == 1
    assert result.weekly_hours == 12
    assert result.total_hours == 12
    assert result.expected_duration == "约1周（每周12小时）"


@pytest.mark.parametrize("budget", [2, 12])
def test_learning_path_budget_allocation_is_positive_and_exact(budget: int) -> None:
    groups = [
        ("核心技能", ["Python"], 3, "核心技能 Demo"),
        ("重要技能", ["PostgreSQL"], 2, "重要技能 Demo"),
        ("辅助技能", ["Docker"], 2, "辅助技能 Demo"),
        ("项目实战", ["项目整合"], 3, "综合项目"),
    ]

    fitted = RecommendationService._fit_groups_to_budget(groups, budget)

    assert len(fitted) == min(len(groups), budget)
    assert all(group[2] >= 1 for group in fitted)
    assert sum(group[2] for group in fitted) == budget


def test_get_recommendation_returns_persisted_empty_aggregate() -> None:
    service, repository, _ = make_service()
    repository.get_recommendation_by_id = AsyncMock(
        return_value=RecommendationRow(
            recommendation_id="rec_1",
            match_id="match_1",
            created_at=NOW,
            items=[],
        )
    )

    result = asyncio.run(
        service.get_recommendation(
            GetRecommendationQuery(
                workspace=make_workspace(),
                recommendation_id="rec_1",
            )
        )
    )

    assert result is not None
    assert result.recommendation_id == "rec_1"
    assert result.items == []
    assert result.created_at == NOW


def test_get_learning_path_uses_persisted_aggregate_budget() -> None:
    step = LearningPathStep(
        workspace_id="ws_a",
        learning_path_step_id="step_1",
        learning_path_id="path_1",
        match_id="match_1",
        step_order=1,
        title="巩固现有技能",
        target_skills=["项目实践"],
        estimated_weeks=1,
        weekly_hours=12,
        deliverable="完成综合项目",
        resources=[],
    )
    service, repository, _ = make_service()
    repository.get_learning_path_by_id = AsyncMock(
        return_value=LearningPathRow(
            learning_path_id="path_1",
            match_id="match_1",
            requested_time_budget_weeks=1,
            total_weeks=1,
            weekly_hours=12,
            created_at=NOW,
            steps=[step],
        )
    )

    result = asyncio.run(
        service.get_learning_path(
            GetLearningPathQuery(
                workspace=make_workspace(),
                learning_path_id="path_1",
            )
        )
    )

    assert result is not None
    assert result.requested_time_budget_weeks == 1
    assert result.total_weeks == 1
    assert result.weekly_hours == 12
    assert result.total_hours == 12
    assert result.expected_duration == "约1周（每周12小时）"
    assert result.created_at == NOW


def test_matching_artifact_models_include_parent_foreign_keys() -> None:
    from artifex.models import Base

    assert {"recommendations", "learning_paths"} <= set(Base.metadata.tables)
    recommendation_fk_names = {
        constraint.name
        for constraint in Base.metadata.tables[
            "recommendation_items"
        ].foreign_key_constraints
    }
    path_fk_names = {
        constraint.name
        for constraint in Base.metadata.tables[
            "learning_path_steps"
        ].foreign_key_constraints
    }

    assert "fk_recommendation_items_workspace_recommendation" in recommendation_fk_names
    assert "fk_learning_path_steps_workspace_path" in path_fk_names


@pytest.mark.parametrize("artifact", ["recommendation", "learning_path"])
def test_create_artifact_endpoint_maps_target_job_mismatch_to_conflict(
    artifact: str,
) -> None:
    request = MagicMock()
    request.state.workspace_context = make_workspace()
    service = MagicMock(spec=RecommendationService)
    mismatch = TargetJobMismatchError("job_other", "job_1")

    if artifact == "recommendation":
        service.create_recommendations = AsyncMock(side_effect=mismatch)
        response = asyncio.run(
            create_recommendation(
                request,
                CreateRecommendationRequest(
                    match_id="match_1",
                    target_job_id="job_other",
                ),
                service,
            )
        )
    else:
        service.create_learning_path = AsyncMock(side_effect=mismatch)
        response = asyncio.run(
            create_learning_path(
                request,
                CreateLearningPathRequest(
                    match_id="match_1",
                    target_job_id="job_other",
                ),
                service,
            )
        )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    assert json.loads(response.body)["error"]["code"] == "TARGET_JOB_MISMATCH"


def _path_row(*, steps: int = 2) -> LearningPathRow:
    return LearningPathRow(
        learning_path_id="path_1",
        match_id="match_1",
        requested_time_budget_weeks=4,
        total_weeks=4,
        weekly_hours=10,
        created_at=NOW,
        steps=[
            LearningPathStep(
                workspace_id="ws_a",
                learning_path_step_id=f"step_{order}",
                learning_path_id="path_1",
                match_id="match_1",
                step_order=order,
                title=f"步骤 {order}",
                target_skills=["Python"],
                estimated_weeks=2,
                weekly_hours=10,
                deliverable="Demo",
                resources=[],
            )
            for order in range(1, steps + 1)
        ],
    )


def _match(match_id: str, score: float, *, job_id: str = "job_1") -> MatchResult:
    return MatchResult(
        workspace_id="ws_a",
        match_id=match_id,
        target_job_id=job_id,
        status=MatchStatus.SUCCEEDED.value,
        overall_score=score,
        created_at=NOW,
        updated_at=NOW,
    )


def test_learning_progress_event_accepts_only_real_same_job_assessment() -> None:
    service, repository, _ = make_service()
    repository.get_learning_path_by_id = AsyncMock(return_value=_path_row())
    repository.get_match_by_id = AsyncMock(
        side_effect=[_match("match_1", 0.6), _match("match_2", 0.8)]
    )

    result = asyncio.run(
        service.create_learning_path_progress_event(
            CreateLearningPathProgressEventCommand(
                workspace=make_workspace(),
                learning_path_id="path_1",
                step_order=1,
                status="completed",
                evidence_refs=("artifact://demo",),
                note="完成项目",
                assessment_match_id="match_2",
                observed_at=NOW,
            )
        )
    )

    assert result.assessment_score == 0.8
    assert result.score_kind == "actual"
    event = repository.add_learning_path_progress_event.call_args.args[0]
    assert event.assessment_match_id == "match_2"
    assert event.evidence_refs == ["artifact://demo"]


def test_learning_progress_rejects_assessment_for_another_job() -> None:
    service, repository, _ = make_service()
    repository.get_learning_path_by_id = AsyncMock(return_value=_path_row())
    repository.get_match_by_id = AsyncMock(
        side_effect=[
            _match("match_1", 0.6),
            _match("match_other", 0.9, job_id="job_other"),
        ]
    )

    with pytest.raises(AssessmentMatchInvalidError):
        asyncio.run(
            service.create_learning_path_progress_event(
                CreateLearningPathProgressEventCommand(
                    workspace=make_workspace(),
                    learning_path_id="path_1",
                    step_order=1,
                    status="completed",
                    evidence_refs=(),
                    note=None,
                    assessment_match_id="match_other",
                    observed_at=NOW,
                )
            )
        )
    repository.add_learning_path_progress_event.assert_not_called()


def test_learning_progress_rejects_baseline_match_as_later_assessment() -> None:
    service, repository, _ = make_service()
    repository.get_learning_path_by_id = AsyncMock(return_value=_path_row())
    baseline = _match("match_1", 0.6)
    repository.get_match_by_id = AsyncMock(side_effect=[baseline, baseline])

    with pytest.raises(AssessmentMatchInvalidError):
        asyncio.run(
            service.create_learning_path_progress_event(
                CreateLearningPathProgressEventCommand(
                    workspace=make_workspace(),
                    learning_path_id="path_1",
                    step_order=1,
                    status="completed",
                    evidence_refs=(),
                    note=None,
                    assessment_match_id="match_1",
                    observed_at=NOW,
                )
            )
        )
    repository.add_learning_path_progress_event.assert_not_called()


def test_learning_progress_derives_latest_step_state_and_actual_score_timeline() -> (
    None
):
    service, repository, _ = make_service()
    repository.get_learning_path_by_id = AsyncMock(return_value=_path_row())
    baseline = _match("match_1", 0.6)
    assessment = _match("match_2", 0.8)
    repository.get_match_by_id = AsyncMock(return_value=baseline)
    first = LearningPathProgressEvent(
        workspace_id="ws_a",
        event_id="event_1",
        learning_path_id="path_1",
        step_order=1,
        status="in_progress",
        evidence_refs=[],
        note=None,
        assessment_match_id=None,
        observed_at=NOW,
        created_at=NOW,
    )
    completed = LearningPathProgressEvent(
        workspace_id="ws_a",
        event_id="event_2",
        learning_path_id="path_1",
        step_order=1,
        status="completed",
        evidence_refs=["artifact://demo"],
        note=None,
        assessment_match_id="match_2",
        observed_at=NOW,
        created_at=NOW,
    )
    repository.list_learning_path_progress_events = AsyncMock(
        return_value=[
            LearningPathProgressEventRow(first, None),
            LearningPathProgressEventRow(completed, assessment),
        ]
    )

    result = asyncio.run(
        service.get_learning_path_progress(
            GetLearningPathProgressQuery(
                workspace=make_workspace(),
                learning_path_id="path_1",
            )
        )
    )

    assert result.completed_steps == 1
    assert result.total_steps == 2
    assert result.completion_rate == 0.5
    assert result.steps[0].status == "completed"
    assert result.steps[1].status == "not_started"
    assert [item.score for item in result.score_timeline] == [0.6, 0.8]
    assert all(item.score_kind == "actual" for item in result.score_timeline)
    assert result.simulated_score is None
    assert result.simulated_score_status == "unavailable"


def test_learning_progress_model_has_workspace_constrained_foreign_keys() -> None:
    from artifex.models import Base

    table = Base.metadata.tables["learning_path_progress_events"]
    foreign_key_names = {
        constraint.name for constraint in table.foreign_key_constraints
    }
    assert "fk_learning_path_progress_events_workspace_path" in foreign_key_names
    assert "fk_learning_path_progress_events_workspace_match" in foreign_key_names
