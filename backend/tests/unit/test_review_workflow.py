from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml
from fastapi.responses import JSONResponse

from artifex.api.routers.reviews import transition_review_item
from artifex.api.schemas.review import ReviewTransitionRequest
from artifex.core.middleware import request_id_var
from artifex.main import create_app
from artifex.identity.permissions import WorkspaceRole
from artifex.identity.types import Principal, WorkspaceContext
from artifex.models.audit import AuditLog
from artifex.models.enums import (
    ReviewAction,
    ReviewResourceType,
    ReviewStatus,
)
from artifex.models.job import Job, JobVersion
from artifex.models.occupation_field import OccupationField
from artifex.models.skill import Skill
from artifex.ontology.review_workflow import (
    ReviewItemNotFoundError,
    ReviewNoteRequiredError,
    ReviewStatusConflictError,
    ReviewTransitionCommand,
    ReviewTransitionConflictError,
    ReviewTransitionResult,
    ReviewWorkflowService,
    allowed_actions,
    next_status,
)
from artifex.storage.postgres.review_workflow import ReviewItemRow
from artifex.storage.postgres.review_workflow import ReviewWorkflowRepository


ROOT = Path(__file__).resolve().parents[3]


def make_job(*, status: str = "draft", current_version: int = 1) -> Job:
    return Job(
        job_id="job_001",
        normalized_name="machine_learning_engineer",
        field="artificial_intelligence",
        level="senior",
        status=status,
        current_version=current_version,
    )


def make_version(
    *,
    status: str = "draft",
    version: int = 1,
) -> JobVersion:
    return JobVersion(
        job_version_id=f"jv_{version:03d}",
        job_id="job_001",
        version=version,
        job_name="机器学习工程师",
        definition="负责机器学习系统研发。",
        confidence=0.9,
        review_status=status,
    )


def make_skill(*, status: str = "draft") -> Skill:
    return Skill(
        skill_id="skill_python",
        name="Python",
        normalized_name="python",
        category="software_development",
        status=status,
    )


def make_field(*, status: str = "draft") -> OccupationField:
    return OccupationField(
        code="cyber_security",
        display_name="网络安全",
        description="网络攻防和安全工程",
        status=status,
    )


def make_service() -> tuple[
    ReviewWorkflowService,
    MagicMock,
    MagicMock,
    MagicMock,
]:
    repository = MagicMock()
    repository.flush = AsyncMock()
    repository.archive_other_published_job_versions = AsyncMock(return_value=())
    audit_repository = MagicMock()
    audit_repository.record_review_transition.return_value = AuditLog(
        audit_id="audit_review_001",
        action="review.submit",
        resource_type="job_version",
        resource_id="jv_001",
    )
    outbox_repository = MagicMock()
    return (
        ReviewWorkflowService(
            repository,
            audit_repository,
            outbox_repository,
        ),
        repository,
        audit_repository,
        outbox_repository,
    )


@pytest.mark.parametrize(
    ("current", "action", "target"),
    [
        (ReviewStatus.DRAFT, ReviewAction.SUBMIT, ReviewStatus.NEEDS_REVIEW),
        (
            ReviewStatus.NEEDS_REVIEW,
            ReviewAction.APPROVE,
            ReviewStatus.APPROVED,
        ),
        (
            ReviewStatus.NEEDS_REVIEW,
            ReviewAction.REJECT,
            ReviewStatus.REJECTED,
        ),
        (
            ReviewStatus.NEEDS_REVIEW,
            ReviewAction.WITHDRAW,
            ReviewStatus.DRAFT,
        ),
        (
            ReviewStatus.APPROVED,
            ReviewAction.PUBLISH,
            ReviewStatus.PUBLISHED,
        ),
        (
            ReviewStatus.APPROVED,
            ReviewAction.WITHDRAW,
            ReviewStatus.DRAFT,
        ),
        (
            ReviewStatus.REJECTED,
            ReviewAction.SUBMIT,
            ReviewStatus.NEEDS_REVIEW,
        ),
        (
            ReviewStatus.PUBLISHED,
            ReviewAction.ARCHIVE,
            ReviewStatus.ARCHIVED,
        ),
    ],
)
def test_transition_matrix(
    current: ReviewStatus,
    action: ReviewAction,
    target: ReviewStatus,
) -> None:
    assert next_status(current, action) == target
    assert action in allowed_actions(current)


@pytest.mark.parametrize("status", list(ReviewStatus))
def test_transition_matrix_rejects_every_undeclared_action(
    status: ReviewStatus,
) -> None:
    declared = set(allowed_actions(status))
    for action in ReviewAction:
        if action in declared:
            continue
        with pytest.raises(ReviewTransitionConflictError):
            next_status(status, action)


def test_job_version_runs_the_review_publish_archive_lifecycle() -> None:
    service, repository, audit_repository, outbox_repository = make_service()
    job = make_job()
    version = make_version()
    repository.get_job_version_for_update = AsyncMock(
        return_value=(version, job)
    )

    async def run_lifecycle() -> list[ReviewTransitionResult]:
        results = []
        for action, expected, note in (
            (ReviewAction.SUBMIT, ReviewStatus.DRAFT, None),
            (ReviewAction.APPROVE, ReviewStatus.NEEDS_REVIEW, "审核通过"),
            (ReviewAction.PUBLISH, ReviewStatus.APPROVED, None),
            (ReviewAction.ARCHIVE, ReviewStatus.PUBLISHED, "版本停止使用"),
        ):
            results.append(
                await service.transition(
                    ReviewTransitionCommand(
                        resource_type=ReviewResourceType.JOB_VERSION,
                        resource_id=version.job_version_id,
                        action=action,
                        expected_status=expected,
                        actor_id="reviewer@example.com",
                        note=note,
                    )
                )
            )
        return results

    results = asyncio.run(run_lifecycle())

    assert [result.status for result in results] == [
        ReviewStatus.NEEDS_REVIEW,
        ReviewStatus.APPROVED,
        ReviewStatus.PUBLISHED,
        ReviewStatus.ARCHIVED,
    ]
    assert version.review_status == ReviewStatus.ARCHIVED.value
    assert version.reviewer == "reviewer@example.com"
    assert version.review_note == "审核通过"
    assert version.published_at is not None
    assert job.status == ReviewStatus.ARCHIVED.value
    assert job.published_version is None
    repository.archive_other_published_job_versions.assert_awaited_once_with(
        job_id="job_001",
        published_job_version_id="jv_001",
    )
    outbox_repository.enqueue_job_published.assert_called_once_with(
        job_id="job_001",
        job_version_id="jv_001",
    )
    outbox_repository.enqueue_job_archived.assert_called_once_with(
        job_id="job_001",
        job_version_id="jv_001",
    )
    assert audit_repository.record_review_transition.call_count == 4
    assert repository.flush.await_count == 4


def test_skill_rejection_requires_note_and_can_be_resubmitted() -> None:
    service, repository, _, _ = make_service()
    skill = make_skill(status=ReviewStatus.NEEDS_REVIEW.value)
    repository.get_skill_for_update = AsyncMock(return_value=skill)

    with pytest.raises(ReviewNoteRequiredError):
        asyncio.run(
            service.transition(
                ReviewTransitionCommand(
                    resource_type=ReviewResourceType.SKILL,
                    resource_id=skill.skill_id,
                    action=ReviewAction.REJECT,
                    expected_status=ReviewStatus.NEEDS_REVIEW,
                    actor_id="reviewer@example.com",
                )
            )
        )

    rejected = asyncio.run(
        service.transition(
            ReviewTransitionCommand(
                resource_type=ReviewResourceType.SKILL,
                resource_id=skill.skill_id,
                action=ReviewAction.REJECT,
                expected_status=ReviewStatus.NEEDS_REVIEW,
                actor_id="reviewer@example.com",
                note="描述缺少边界",
            )
        )
    )
    resubmitted = asyncio.run(
        service.transition(
            ReviewTransitionCommand(
                resource_type=ReviewResourceType.SKILL,
                resource_id=skill.skill_id,
                action=ReviewAction.SUBMIT,
                expected_status=ReviewStatus.REJECTED,
                actor_id="editor@example.com",
            )
        )
    )

    assert rejected.status == ReviewStatus.REJECTED
    assert resubmitted.status == ReviewStatus.NEEDS_REVIEW


def test_stale_expected_status_is_rejected_under_row_lock() -> None:
    service, repository, audit_repository, _ = make_service()
    field = make_field(status=ReviewStatus.APPROVED.value)
    repository.get_field_for_update = AsyncMock(return_value=field)

    with pytest.raises(ReviewStatusConflictError, match="actual='approved'"):
        asyncio.run(
            service.transition(
                ReviewTransitionCommand(
                    resource_type=ReviewResourceType.OCCUPATION_FIELD,
                    resource_id=field.code,
                    action=ReviewAction.APPROVE,
                    expected_status=ReviewStatus.NEEDS_REVIEW,
                    actor_id="reviewer@example.com",
                )
            )
        )

    audit_repository.record_review_transition.assert_not_called()
    repository.flush.assert_not_awaited()


def test_non_current_job_version_cannot_be_submitted_or_published() -> None:
    service, repository, _, _ = make_service()
    job = make_job(status="approved", current_version=2)
    version = make_version(status="approved", version=1)
    repository.get_job_version_for_update = AsyncMock(
        return_value=(version, job)
    )

    with pytest.raises(ReviewTransitionConflictError, match="最新版本"):
        asyncio.run(
            service.transition(
                ReviewTransitionCommand(
                    resource_type=ReviewResourceType.JOB_VERSION,
                    resource_id=version.job_version_id,
                    action=ReviewAction.PUBLISH,
                    expected_status=ReviewStatus.APPROVED,
                    actor_id="publisher@example.com",
                )
            )
        )


def test_publishing_new_job_version_audits_the_superseded_version() -> None:
    service, repository, audit_repository, _ = make_service()
    job = make_job(status="approved", current_version=2)
    job.published_version = 1
    version = make_version(status="approved", version=2)
    repository.get_job_version_for_update = AsyncMock(
        return_value=(version, job)
    )
    repository.archive_other_published_job_versions = AsyncMock(
        return_value=("jv_001",)
    )

    asyncio.run(
        service.transition(
            ReviewTransitionCommand(
                resource_type=ReviewResourceType.JOB_VERSION,
                resource_id="jv_002",
                action=ReviewAction.PUBLISH,
                expected_status=ReviewStatus.APPROVED,
                actor_id="publisher@example.com",
            )
        )
    )

    supersede_call, publish_call = (
        audit_repository.record_review_transition.call_args_list
    )
    assert supersede_call.kwargs["resource_id"] == "jv_001"
    assert supersede_call.kwargs["action"] == "supersede"
    assert supersede_call.kwargs["from_status"] == "published"
    assert supersede_call.kwargs["to_status"] == "archived"
    assert publish_call.kwargs["resource_id"] == "jv_002"
    assert publish_call.kwargs["action"] == "publish"


def test_review_queue_adds_server_computed_allowed_actions() -> None:
    service, repository, _, _ = make_service()
    repository.list_items = AsyncMock(
        return_value=(
            [
                ReviewItemRow(
                    resource_type="occupation_field",
                    resource_id="cyber_security",
                    title="网络安全",
                    status="needs_review",
                    created_at=datetime(2026, 7, 22, tzinfo=UTC),
                )
            ],
            1,
        )
    )

    result = asyncio.run(
        service.list_items(
            page=1,
            page_size=20,
            resource_type=None,
            status=ReviewStatus.NEEDS_REVIEW,
        )
    )

    assert result.items[0].allowed_actions == (
        ReviewAction.APPROVE,
        ReviewAction.REJECT,
        ReviewAction.WITHDRAW,
    )


def test_repository_builds_one_paginated_union_for_all_resource_types() -> None:
    session = MagicMock()
    session.scalar = AsyncMock(return_value=0)
    execution = MagicMock()
    execution.mappings.return_value.all.return_value = []
    session.execute = AsyncMock(return_value=execution)

    rows, total = asyncio.run(
        ReviewWorkflowRepository(session).list_items(
            page=1,
            page_size=20,
            resource_type=None,
            status=ReviewStatus.NEEDS_REVIEW,
        )
    )

    assert rows == []
    assert total == 0
    page_statement = session.execute.await_args.args[0]
    compiled = " ".join(str(page_statement).split())
    assert compiled.count("UNION ALL") == 2
    assert "job_versions.review_status" in compiled
    assert "job_versions.version = jobs.current_version" in compiled
    assert "job_versions.version = jobs.published_version" in compiled
    assert "skills.status" in compiled
    assert "occupation_fields.status" in compiled
    assert "ORDER BY" in compiled


def test_repository_locks_job_and_version_for_transition() -> None:
    session = MagicMock()
    job = make_job()
    version = make_version()
    execution = MagicMock()
    execution.one_or_none.return_value = (version, job)
    session.execute = AsyncMock(return_value=execution)

    result = asyncio.run(
        ReviewWorkflowRepository(session).get_job_version_for_update("jv_001")
    )

    assert result == (version, job)
    statement = session.execute.await_args.args[0]
    assert statement._for_update_arg is not None
    assert "job_versions.job_version_id" in str(statement)


def test_repository_returns_job_versions_archived_by_new_publication() -> None:
    session = MagicMock()
    scalar_result = MagicMock()
    scalar_result.all.return_value = ["jv_001"]
    session.scalars = AsyncMock(return_value=scalar_result)

    archived = asyncio.run(
        ReviewWorkflowRepository(
            session
        ).archive_other_published_job_versions(
            job_id="job_001",
            published_job_version_id="jv_002",
        )
    )

    assert archived == ("jv_001",)
    statement = session.scalars.await_args.args[0]
    compiled = " ".join(
        str(statement.compile(compile_kwargs={"literal_binds": True})).split()
    )
    assert "UPDATE job_versions SET review_status='archived'" in compiled
    assert "job_versions.job_version_id != 'jv_002'" in compiled
    assert "RETURNING job_versions.job_version_id" in compiled


def test_transition_endpoint_returns_shared_contract_and_maps_errors() -> None:
    service = MagicMock(spec=ReviewWorkflowService)
    service.transition = AsyncMock(
        return_value=ReviewTransitionResult(
            resource_type=ReviewResourceType.SKILL,
            resource_id="skill_python",
            action=ReviewAction.APPROVE,
            from_status=ReviewStatus.NEEDS_REVIEW,
            status=ReviewStatus.APPROVED,
            allowed_actions=(ReviewAction.PUBLISH, ReviewAction.WITHDRAW),
            audit_id="audit_review_001",
        )
    )
    payload = ReviewTransitionRequest(
        action=ReviewAction.APPROVE,
        expected_status=ReviewStatus.NEEDS_REVIEW,
        note="审核通过",
    )
    request = SimpleNamespace(
        state=SimpleNamespace(
            principal=Principal(
                auth_kind="session",
                actor_id="reviewer@example.com",
                user_id="reviewer@example.com",
            ),
            workspace_context=WorkspaceContext(
                workspace_id="ws_default",
                organization_id="org_default",
                role=WorkspaceRole.REVIEWER,
                reviewer_can_run_agent=False,
            ),
        )
    )

    token = request_id_var.set("req_review_transition_001")
    try:
        response = asyncio.run(
            transition_review_item(
                ReviewResourceType.SKILL,
                "skill_python",
                payload,
                request,  # type: ignore[arg-type]
                service,
            )
        )
    finally:
        request_id_var.reset(token)

    assert response["data"] == {
        "resource_type": "skill",
        "resource_id": "skill_python",
        "action": "approve",
        "from_status": "needs_review",
        "status": "approved",
        "allowed_actions": ["publish", "withdraw"],
        "audit_id": "audit_review_001",
    }
    command = service.transition.await_args.args[0]
    assert command.request_id == "req_review_transition_001"
    assert command.actor_id == "reviewer@example.com"

    service.transition = AsyncMock(
        side_effect=ReviewItemNotFoundError("missing")
    )
    missing = asyncio.run(
        transition_review_item(
            ReviewResourceType.SKILL,
            "missing",
            payload,
            request,  # type: ignore[arg-type]
            service,
        )
    )
    assert isinstance(missing, JSONResponse)
    assert missing.status_code == 404
    assert json.loads(missing.body)["error"]["code"] == (
        "REVIEW_ITEM_NOT_FOUND"
    )


def test_runtime_and_static_contract_expose_only_shared_review_routes() -> None:
    runtime_paths = create_app().openapi()["paths"]
    static_paths = yaml.safe_load(
        (ROOT / "contracts/api/openapi.yaml").read_text(encoding="utf-8")
    )["paths"]

    assert "/api/v1/review-items" in runtime_paths
    assert (
        "/api/v1/review-items/{resource_type}/{resource_id}/transitions"
        in runtime_paths
    )
    assert "/review-items" in static_paths
    assert "/review-items/{resource_type}/{resource_id}/transitions" in static_paths
    for old_path in (
        "/api/v1/jobs/{job_id}/publish",
        "/api/v1/skills/{skill_id}/publish",
        "/api/v1/fields/{code}/publish",
        "/api/v1/fields/{code}/archive",
    ):
        assert old_path not in runtime_paths
