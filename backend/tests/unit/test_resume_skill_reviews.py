from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi.responses import JSONResponse

from artifex.api.routers.resume_skill_reviews import (
    approve_resume_skill_candidate,
    reject_resume_skill_candidate,
)
from artifex.api.schemas.resume_skill_review import (
    ApproveResumeSkillCandidateRequest,
    RejectResumeSkillCandidateRequest,
)
from artifex.identity.types import Principal
from artifex.models.resume import ResumeSkillReviewCandidate
from artifex.ontology.resume_skill_review import (
    ApproveResumeSkillCandidateCommand,
    RejectResumeSkillCandidateCommand,
    ResumeSkillReviewCandidateNotFoundError,
    ResumeSkillReviewConflictError,
    ResumeSkillReviewService,
)
from artifex.storage.postgres.audit import AuditLogRepository
from artifex.storage.postgres.resumes import ResumeRepository


def make_candidate() -> ResumeSkillReviewCandidate:
    now = datetime.now(UTC)
    return ResumeSkillReviewCandidate(
        candidate_id="rscand_001",
        proposed_name="Lang Graph Framework",
        normalized_name="langgraphframework",
        proposed_category="data_ai",
        confidence=Decimal("0.9100"),
        status="pending",
        approved_resume_skill_id=None,
        reviewed_by=None,
        review_note=None,
        reviewed_at=None,
        created_at=now,
        updated_at=now,
    )


def make_service():
    repository = MagicMock(spec=ResumeRepository)
    repository.get_review_candidate_for_update = AsyncMock(
        return_value=make_candidate()
    )
    repository.resolve_skill = AsyncMock(return_value=(None, None, False))
    repository.resolve_review_candidate_occurrences = AsyncMock(return_value=2)
    repository.reject_review_candidate_occurrences = AsyncMock(return_value=2)
    repository.list_candidate_evidence = AsyncMock(return_value=[])
    repository.count_candidate_occurrences = AsyncMock(return_value=2)
    repository.flush = AsyncMock()
    audit_repository = MagicMock(spec=AuditLogRepository)
    session = MagicMock()
    session.rollback = AsyncMock()
    return (
        ResumeSkillReviewService(repository, audit_repository, session),
        repository,
        audit_repository,
        session,
    )


def test_approve_candidate_creates_catalog_skill_and_resolves_occurrences() -> None:
    service, repository, audit_repository, _ = make_service()

    result = asyncio.run(
        service.approve(
            ApproveResumeSkillCandidateCommand(
                candidate_id="rscand_001",
                canonical_name="LangGraph",
                category="data_ai",
                aliases=("Lang Graph",),
                description="LLM workflow framework",
                actor_id="reviewer_001",
                note="确认是独立技能",
                request_id="req_001",
            )
        )
    )

    skill = repository.add_skill.call_args.args[0]
    aliases = repository.add_skill_aliases.call_args.args[0]
    assert skill.resume_skill_id.startswith("rskill_")
    assert skill.name == "LangGraph"
    assert skill.normalized_name == "langgraph"
    assert {alias.normalized_alias for alias in aliases} == {
        "langgraphframework",
    }
    repository.resolve_review_candidate_occurrences.assert_awaited_once_with(
        candidate_id="rscand_001",
        resume_skill_id=skill.resume_skill_id,
        category="data_ai",
    )
    audit_repository.record_resume_skill_candidate_review.assert_called_once()
    assert result.status == "approved"
    assert result.approved_resume_skill_id == skill.resume_skill_id
    assert result.occurrence_count == 2


def test_list_candidates_builds_async_results_sequentially() -> None:
    service, repository, _, _ = make_service()
    first = make_candidate()
    second = make_candidate()
    second.candidate_id = "rscand_002"
    second.proposed_name = "DSPy"
    second.normalized_name = "dspy"
    repository.list_review_candidates = AsyncMock(
        return_value=(
            [
                SimpleNamespace(candidate=first, occurrence_count=2),
                SimpleNamespace(candidate=second, occurrence_count=1),
            ],
            2,
        )
    )

    result = asyncio.run(service.list_candidates(page=1, page_size=20, status=None))

    assert [item.candidate_id for item in result.items] == [
        "rscand_001",
        "rscand_002",
    ]
    assert [item.occurrence_count for item in result.items] == [2, 1]
    assert repository.list_candidate_evidence.await_count == 2


def test_approve_candidate_rejects_existing_catalog_name() -> None:
    service, repository, _, _ = make_service()
    repository.resolve_skill = AsyncMock(return_value=(object(), "alias", False))

    try:
        asyncio.run(
            service.approve(
                ApproveResumeSkillCandidateCommand(
                    candidate_id="rscand_001",
                    canonical_name="LangGraph",
                    category="data_ai",
                    aliases=(),
                    description=None,
                    actor_id="reviewer_001",
                    note=None,
                    request_id=None,
                )
            )
        )
    except ResumeSkillReviewConflictError as error:
        assert "已存在" in str(error)
    else:
        raise AssertionError("expected duplicate skill conflict")


def test_approve_candidate_rejects_existing_catalog_alias() -> None:
    service, repository, _, _ = make_service()
    repository.resolve_skill = AsyncMock(
        side_effect=[(None, None, False), (object(), "alias", False)]
    )

    try:
        asyncio.run(
            service.approve(
                ApproveResumeSkillCandidateCommand(
                    candidate_id="rscand_001",
                    canonical_name="LangGraph",
                    category="data_ai",
                    aliases=(),
                    description=None,
                    actor_id="reviewer_001",
                    note=None,
                    request_id=None,
                )
            )
        )
    except ResumeSkillReviewConflictError as error:
        assert "别名" in str(error)
    else:
        raise AssertionError("expected duplicate alias conflict")


def test_reject_candidate_marks_all_occurrences_unresolved() -> None:
    service, repository, audit_repository, _ = make_service()

    result = asyncio.run(
        service.reject(
            RejectResumeSkillCandidateCommand(
                candidate_id="rscand_001",
                actor_id="reviewer_001",
                note="这是产品名，不是技能",
                request_id="req_002",
            )
        )
    )

    repository.reject_review_candidate_occurrences.assert_awaited_once_with(
        "rscand_001"
    )
    audit_repository.record_resume_skill_candidate_review.assert_called_once()
    assert result.status == "rejected"
    assert result.review_note == "这是产品名，不是技能"


def test_approve_endpoint_maps_review_conflict() -> None:
    service = MagicMock(spec=ResumeSkillReviewService)
    service.approve = AsyncMock(
        side_effect=ResumeSkillReviewConflictError("候选技能已经处理")
    )
    payload = ApproveResumeSkillCandidateRequest(
        canonical_name="LangGraph",
        category="data_ai",
    )
    request = SimpleNamespace(
        state=SimpleNamespace(
            principal=Principal(
                auth_kind="session",
                actor_id="reviewer_001",
                user_id="reviewer_001",
            )
        )
    )

    response = asyncio.run(
        approve_resume_skill_candidate(
            "rscand_001",
            payload,
            request,  # type: ignore[arg-type]
            service,
        )
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 409
    assert json.loads(response.body)["error"]["code"] == (
        "RESUME_SKILL_REVIEW_CONFLICT"
    )


def test_reject_endpoint_maps_missing_candidate() -> None:
    service = MagicMock(spec=ResumeSkillReviewService)
    service.reject = AsyncMock(
        side_effect=ResumeSkillReviewCandidateNotFoundError("rscand_missing")
    )
    payload = RejectResumeSkillCandidateRequest(
        note="重复候选",
    )
    request = SimpleNamespace(
        state=SimpleNamespace(
            principal=Principal(
                auth_kind="session",
                actor_id="reviewer_001",
                user_id="reviewer_001",
            )
        )
    )

    response = asyncio.run(
        reject_resume_skill_candidate(
            "rscand_missing",
            payload,
            request,  # type: ignore[arg-type]
            service,
        )
    )

    assert isinstance(response, JSONResponse)
    assert response.status_code == 404
    assert json.loads(response.body)["error"]["code"] == (
        "RESUME_SKILL_CANDIDATE_NOT_FOUND"
    )
