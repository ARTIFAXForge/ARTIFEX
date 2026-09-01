from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.identity.permissions import WorkspaceRole
from artifex.identity.types import WorkspaceContext
from artifex.ingestion.resume_service import (
    ResumeInvalidStateError,
    ResumeService,
)
from artifex.extraction.candidate_evidence import (
    CANDIDATE_EVIDENCE_BUILDER_VERSION,
    build_candidate_evidence_profile,
)
from artifex.matching.service import (
    CreateMatchCommand,
    MatchInputChangedError,
    MatchingService,
    ResumeNotFoundError as MatchResumeNotFoundError,
)
from artifex.models.job import JobVersion
from artifex.models.matching_evidence import CandidateEvidenceBuildRun
from artifex.models.resume import (
    Resume,
    ResumeParseRun,
    ResumeParseStage,
    ResumeParseStatus,
    ResumeReview,
    ResumeReviewStatus,
    ResumeRunSkillReviewStatus,
    ResumeWorkflowDisposition,
    WORKBENCH_VISIBLE_DISPOSITIONS,
)
from artifex.storage.files import ResumeFileStorage
from artifex.storage.postgres.jobs import JobDetailRow, JobRepository
from artifex.storage.postgres.matching import MatchingRepository
from artifex.storage.postgres.resumes import ResumeRepository


NOW = datetime(2026, 8, 28, 12, 0, tzinfo=UTC)


def _workspace() -> WorkspaceContext:
    return WorkspaceContext(
        workspace_id="ws_1",
        organization_id="org_1",
        role=WorkspaceRole.OWNER,
        reviewer_can_run_agent=True,
    )


def _extractor() -> SimpleNamespace:
    return SimpleNamespace(
        model_name="test-model",
        runtime_provider="test",
        endpoint_hostname="test.local",
        output_strategy="prompted_json",
        runtime_version="test-runtime/1.0",
        graph_version="test-graph/1.0",
        prompt_version="1.0.0",
        schema_version="1.0.0",
        extractor_version="llm-resume-extractor/1.0.0",
    )


def _resume_service(
    repository: MagicMock | None = None,
) -> tuple[ResumeService, MagicMock, MagicMock, MagicMock]:
    repository = repository or MagicMock(spec=ResumeRepository)
    repository.flush = AsyncMock()
    storage = MagicMock(spec=ResumeFileStorage)
    storage.delete = AsyncMock()
    session = MagicMock(spec=AsyncSession)
    session.info = {}
    session.rollback = AsyncMock()
    service = ResumeService(repository, session, storage, _extractor(), 1024)
    return service, repository, storage, session


def _job_detail(
    *,
    job_version_id: str = "jobv_1",
    version_number: int = 1,
) -> JobDetailRow:
    version = JobVersion(
        job_version_id=job_version_id,
        job_id="job_1",
        version=version_number,
        job_name="后端工程师",
        definition="负责后端平台建设",
        confidence=Decimal("0.9"),
        review_status="published",
    )
    version.skills = []
    return JobDetailRow(job=SimpleNamespace(job_id="job_1"), version=version)


def _parse_run(
    *,
    parse_run_id: str = "rprun_confirmed",
    run_no: int = 2,
    parsed_result: dict | None = None,
    cleaning_result: dict | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        parse_run_id=parse_run_id,
        resume_id="resume_1",
        run_no=run_no,
        status=ResumeParseStatus.SUCCEEDED.value,
        cleaned_content_hash="c" * 64,
        extraction_fingerprint=f"fingerprint-{parse_run_id}",
        parser_version="resume-cleaner/1.0.0",
        prompt_version="1.0.0",
        schema_version="1.0.0",
        extractor_version="llm-resume-extractor/1.0.0",
        cleaning_result=cleaning_result
        or {
            "segments": [
                {"segment_id": "seg_python", "text": "使用 Python 开发 API"},
                {"segment_id": "seg_java", "text": "使用 Java 开发服务"},
            ]
        },
        parsed_result=parsed_result
        or {
            "work_experiences": [],
            "project_experiences": [],
            "evidence_profile": {"must_not": "be reused after a review edit"},
        },
    )


def _run_skill(
    *,
    row_id: str,
    name: str,
    canonical_skill_id: str,
    review_status: str = ResumeRunSkillReviewStatus.UNREVIEWED.value,
    name_override: str | None = None,
    segment_id: str = "seg_python",
) -> SimpleNamespace:
    return SimpleNamespace(
        resume_run_skill_id=row_id,
        source_skill_index=0,
        resume_skill_id=f"resume_skill_{row_id}",
        canonical_skill_id=canonical_skill_id,
        extracted_name=name,
        normalized_name=name.casefold(),
        extracted_category="programming_language",
        confidence=Decimal("0.9"),
        evidence_segment_ids=[segment_id],
        resolution_status="resolved",
        resolution_method="exact_name",
        review_status=review_status,
        name_override=name_override,
        level="advanced",
        level_override=None,
        is_manual=False,
    )


def _snapshot_service(
    *,
    skills: list[SimpleNamespace],
    review: SimpleNamespace,
    canonical_by_name: dict[str, SimpleNamespace] | None = None,
) -> tuple[MatchingService, MagicMock, MagicMock]:
    resume_repository = MagicMock(spec=ResumeRepository)
    resume_repository.list_run_skills = AsyncMock(return_value=skills)
    resume_repository.list_mappings = AsyncMock(return_value=[])
    resume_repository.get_review = AsyncMock(return_value=review)
    resume_repository.get_candidate_evidence_run = AsyncMock(
        return_value=SimpleNamespace(evidence_run_id="evidence_original")
    )
    job_repository = MagicMock(spec=JobRepository)
    job_repository.get_skills_by_normalized_names = AsyncMock(
        return_value=canonical_by_name or {}
    )
    job_repository.get_skills_by_ids = AsyncMock(return_value=[])
    service = MatchingService(
        MagicMock(spec=MatchingRepository),
        job_repository,
        resume_repository,
        MagicMock(spec=AsyncSession),
    )
    return service, resume_repository, job_repository


def _rebuilt_profile() -> SimpleNamespace:
    return SimpleNamespace(episodes=[], capability_claims=[])


def test_latest_confirmed_run_sql_requires_confirmed_review_and_active_resume() -> None:
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=None)

    asyncio.run(
        ResumeRepository(session).get_latest_confirmed_run(
            "resume_1",
            for_update=True,
        )
    )

    statement = session.scalar.await_args.args[0]
    compiled = statement.compile(dialect=postgresql.dialect())
    sql = " ".join(str(compiled).split())
    assert "JOIN resume_reviews" in sql
    assert "resume_reviews.parse_run_id = resume_parse_runs.parse_run_id" in sql
    assert "resume_reviews.status" in sql
    assert "resumes.workflow_disposition" in sql
    assert ResumeReviewStatus.CONFIRMED.value in compiled.params.values()
    # 被忽略的简历必须挡在外面；手工录入的属于工作台里仍在处理的简历，
    # 确认后同样可以被匹配引用，所以两个可见状态都在白名单里。
    assert (
        list(compiled.params.values()).count(list(WORKBENCH_VISIBLE_DISPOSITIONS)) == 1
    )
    assert ResumeWorkflowDisposition.IGNORED.value not in [
        value
        for values in compiled.params.values()
        if isinstance(values, list)
        for value in values
    ]
    assert ResumeParseStatus.SUCCEEDED.value in compiled.params.values()
    assert "ORDER BY resume_parse_runs.run_no DESC" in sql
    assert "FOR UPDATE OF resume_parse_runs" in sql


def test_create_match_rejects_unconfirmed_resume_even_when_a_succeeded_run_exists() -> (
    None
):
    match_repository = MagicMock(spec=MatchingRepository)
    match_repository.flush = AsyncMock()
    job_repository = MagicMock(spec=JobRepository)
    job_repository.get_by_id_with_version = AsyncMock(return_value=_job_detail())
    resume_repository = MagicMock(spec=ResumeRepository)
    resume_repository.get_active = AsyncMock(
        return_value=SimpleNamespace(resume_id="resume_1")
    )
    resume_repository.get_latest_confirmed_run = AsyncMock(return_value=None)
    resume_repository.get_latest_succeeded_run = AsyncMock(
        return_value=SimpleNamespace(
            parse_run_id="rprun_unconfirmed",
            status=ResumeParseStatus.SUCCEEDED.value,
        )
    )
    service = MatchingService(
        match_repository,
        job_repository,
        resume_repository,
        MagicMock(spec=AsyncSession),
    )

    with pytest.raises(MatchResumeNotFoundError):
        asyncio.run(
            service.create_match(
                CreateMatchCommand(
                    workspace=_workspace(),
                    target_job_id="job_1",
                    resume_id="resume_1",
                )
            )
        )

    resume_repository.get_latest_confirmed_run.assert_awaited_once_with("resume_1")
    resume_repository.get_latest_succeeded_run.assert_not_awaited()
    match_repository.add_match_result.assert_not_called()


@pytest.mark.parametrize("changed_input", ["job", "resume"])
def test_create_match_discards_model_result_when_reviewed_inputs_change(
    changed_input: str,
) -> None:
    """A model result must not survive a concurrent reviewed-input replacement."""

    model_finished = False
    initial_job = _job_detail()
    replacement_job = _job_detail(job_version_id="jobv_2", version_number=2)
    empty_profile = {"work_experiences": [], "project_experiences": []}
    initial_run = _parse_run(
        parse_run_id="rprun_v1",
        run_no=1,
        parsed_result=empty_profile,
    )
    replacement_run = _parse_run(
        parse_run_id="rprun_v2",
        run_no=2,
        parsed_result=empty_profile,
    )

    async def get_current_job(_job_id: str) -> JobDetailRow:
        if model_finished and changed_input == "job":
            return replacement_job
        return initial_job

    async def get_latest_confirmed_run(
        _resume_id: str,
        *,
        for_update: bool = False,
    ) -> SimpleNamespace:
        del for_update
        if model_finished and changed_input == "resume":
            return replacement_run
        return initial_run

    job_repository = MagicMock(spec=JobRepository)
    job_repository.get_by_id_with_version = AsyncMock(side_effect=get_current_job)
    job_repository.get_by_id_for_update = AsyncMock(
        return_value=SimpleNamespace(job_id="job_1")
    )
    job_repository.get_skills_by_normalized_names = AsyncMock(return_value={})
    job_repository.get_skills_by_ids = AsyncMock(return_value=[])

    review = SimpleNamespace(
        profile_overrides={},
        status=ResumeReviewStatus.CONFIRMED.value,
        revision=1,
    )
    resume_repository = MagicMock(spec=ResumeRepository)
    resume_repository.get_active = AsyncMock(
        return_value=SimpleNamespace(resume_id="resume_1", deleted_at=None)
    )
    resume_repository.get_for_update = AsyncMock(
        return_value=SimpleNamespace(resume_id="resume_1", deleted_at=None)
    )
    resume_repository.get_latest_confirmed_run = AsyncMock(
        side_effect=get_latest_confirmed_run
    )
    # An older confirmed version remains confirmed after a newer run is accepted.
    # Looking up only this exact run is insufficient to detect replacement by v2.
    resume_repository.get_confirmed_run = AsyncMock(return_value=initial_run)
    resume_repository.list_run_skills = AsyncMock(return_value=[])
    resume_repository.list_mappings = AsyncMock(return_value=[])
    resume_repository.get_review = AsyncMock(return_value=review)
    resume_repository.get_candidate_evidence_run = AsyncMock(return_value=None)

    matching_repository = MagicMock(spec=MatchingRepository)
    matching_repository.flush = AsyncMock()
    matching_repository.persist_evidence_report = AsyncMock()
    session = MagicMock(spec=AsyncSession)
    session.rollback = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    service = MatchingService(
        matching_repository,
        job_repository,
        resume_repository,
        session,
    )

    async def finish_model_evaluation(**_kwargs) -> SimpleNamespace:
        nonlocal model_finished
        model_finished = True
        return SimpleNamespace(
            overall_score=0.8,
            dimension_scores={},
            matched_skills=[],
            missing_skills=[],
            advantage_skills=[],
            evidence_report=None,
            candidate_evidence_run_id=None,
            interview_recommendation=None,
            eligibility_status=None,
        )

    service._calculate_match = AsyncMock(  # type: ignore[method-assign]
        side_effect=finish_model_evaluation
    )

    with (
        patch(
            "artifex.matching.service.build_candidate_evidence_profile",
            return_value=_rebuilt_profile(),
        ),
        pytest.raises(MatchInputChangedError),
    ):
        asyncio.run(
            service.create_match(
                CreateMatchCommand(
                    workspace=_workspace(),
                    target_job_id="job_1",
                    resume_id="resume_1",
                )
            )
        )

    service._calculate_match.assert_awaited_once()
    session.rollback.assert_awaited_once_with()
    session.commit.assert_not_awaited()
    matching_repository.add_match_result.assert_not_called()
    matching_repository.flush.assert_not_awaited()
    matching_repository.persist_evidence_report.assert_not_awaited()
    assert job_repository.get_by_id_with_version.await_count == 2
    job_repository.get_by_id_for_update.assert_awaited_once_with("job_1")
    resume_repository.get_confirmed_run.assert_not_awaited()
    if changed_input == "resume":
        assert resume_repository.get_latest_confirmed_run.await_args_list == [
            call("resume_1"),
            call("resume_1", for_update=True),
        ]
        resume_repository.get_for_update.assert_awaited_once_with("resume_1")
    else:
        resume_repository.get_latest_confirmed_run.assert_awaited_once_with("resume_1")
        resume_repository.get_for_update.assert_not_awaited()


def test_reviewed_skill_name_resolves_new_canonical_without_reusing_old_id() -> None:
    renamed = _run_skill(
        row_id="renamed",
        name="Python",
        canonical_skill_id="skill_python",
        name_override="Java",
        segment_id="seg_java",
    )
    java = SimpleNamespace(skill_id="skill_java", name="Java")
    review = SimpleNamespace(
        profile_overrides={},
        status=ResumeReviewStatus.CONFIRMED.value,
        revision=3,
    )
    service, resume_repository, job_repository = _snapshot_service(
        skills=[renamed],
        review=review,
        canonical_by_name={"java": java},
    )

    with patch(
        "artifex.matching.service.build_candidate_evidence_profile",
        return_value=_rebuilt_profile(),
    ):
        snapshot = asyncio.run(
            service._load_resume_candidate_snapshot(
                _parse_run(),
                all_job_skill_ids={"skill_java"},
            )
        )

    job_repository.get_skills_by_normalized_names.assert_awaited_once_with(["java"])
    resume_repository.list_mappings.assert_awaited_once_with([])
    assert "skill_python" not in snapshot.skill_map
    assert "skill_java" in snapshot.skill_map
    assert snapshot.content["run_skills"] == [
        {
            "resume_run_skill_id": "renamed",
            "source_skill_index": 0,
            "resume_skill_id": "resume_skill_renamed",
            "canonical_skill_id": "skill_java",
            "extracted_name": "Python",
            "effective_name": "Java",
            "effective_level": "advanced",
            "review_status": "unreviewed",
            "resolution_status": "resolved",
        }
    ]


def test_removed_skill_rebuilds_evidence_without_removed_skill() -> None:
    active = _run_skill(
        row_id="active",
        name="Python",
        canonical_skill_id="skill_python",
    )
    removed = _run_skill(
        row_id="removed",
        name="Java",
        canonical_skill_id="skill_java",
        review_status=ResumeRunSkillReviewStatus.REMOVED.value,
        segment_id="seg_java",
    )
    review = SimpleNamespace(
        profile_overrides={},
        status=ResumeReviewStatus.CONFIRMED.value,
        revision=4,
    )
    service, _, _ = _snapshot_service(skills=[active, removed], review=review)

    with patch(
        "artifex.matching.service.build_candidate_evidence_profile",
        return_value=_rebuilt_profile(),
    ) as rebuild:
        snapshot = asyncio.run(
            service._load_resume_candidate_snapshot(
                _parse_run(),
                all_job_skill_ids={"skill_python", "skill_java"},
            )
        )

    rebuild.assert_called_once()
    assert rebuild.call_args.kwargs["skills"] == [
        {"name": "Python", "evidence_segment_ids": ["seg_python"]}
    ]
    assert set(snapshot.skill_map) == {"skill_python"}
    assert [item["resume_run_skill_id"] for item in snapshot.content["run_skills"]] == [
        "active"
    ]
    assert snapshot.evidence_run_id is None


def test_experience_override_rebuilds_evidence_with_reviewed_experience() -> None:
    active = _run_skill(
        row_id="active",
        name="Python",
        canonical_skill_id="skill_python",
    )
    review = SimpleNamespace(
        profile_overrides={
            "experiences": {
                "exp_0": {"action": "update", "value": "高级后端工程师"},
                "exp_1": {"action": "remove", "value": None},
                "manual_exp_1": {
                    "action": "add",
                    "origin": "manual",
                    "value": "架构负责人",
                },
            },
            "projects": {
                "manual_proj_1": {
                    "action": "add",
                    "origin": "manual",
                    "value": "技能图谱平台",
                }
            },
        },
        status=ResumeReviewStatus.CONFIRMED.value,
        revision=5,
        confirmed_target_ids=[],
    )
    service, _, _ = _snapshot_service(skills=[active], review=review)
    parse_run = _parse_run(
        parsed_result={
            "work_experiences": [
                {"company": "A", "name": "后端工程师"},
                {"company": "B", "name": "实习生"},
            ],
            "project_experiences": [],
            "evidence_profile": {"must_not": "be reused after a review edit"},
        }
    )

    with patch(
        "artifex.matching.service.build_candidate_evidence_profile",
        return_value=_rebuilt_profile(),
    ) as rebuild:
        snapshot = asyncio.run(
            service._load_resume_candidate_snapshot(
                parse_run,
                all_job_skill_ids={"skill_python"},
            )
        )

    rebuild.assert_called_once()
    assert rebuild.call_args.kwargs["work_experiences"] == [
        {"company": "A", "name": "高级后端工程师"},
        {"name": "架构负责人", "source": "manual_review"},
    ]
    assert rebuild.call_args.kwargs["project_experiences"] == [
        {"project_name": "技能图谱平台", "source": "manual_review"}
    ]
    assert snapshot.content["profile_overrides"] == review.profile_overrides
    assert snapshot.evidence_run_id is None


def _parsed_evidence_profile() -> dict:
    profile = build_candidate_evidence_profile(
        parse_run_id="rprun_confirmed",
        cleaning_result={
            "segments": [
                {
                    "segment_id": "seg_0000000000000001",
                    "section": "work_experience",
                    "text": "后端工程师：使用 Python 开发 API，生产环境上线",
                },
                {"segment_id": "seg_0000000000000002", "text": "使用 Java 开发服务"},
            ]
        },
        work_experiences=[
            {
                "name": "后端工程师",
                "evidence_segment_ids": ["seg_0000000000000001"],
            }
        ],
        project_experiences=[],
        skills=[{"name": "Python", "evidence_segment_ids": ["seg_0000000000000001"]}],
    )
    assert profile.episodes and profile.capability_claims
    return profile.model_dump(mode="json")


def _evidence_parse_run() -> SimpleNamespace:
    return _parse_run(
        parsed_result={
            "work_experiences": [
                {
                    "name": "后端工程师",
                    "evidence_segment_ids": ["seg_0000000000000001"],
                }
            ],
            "project_experiences": [],
            "evidence_profile": _parsed_evidence_profile(),
        },
        cleaning_result={
            "segments": [
                {
                    "segment_id": "seg_0000000000000001",
                    "section": "work_experience",
                    "text": "后端工程师：使用 Python 开发 API，生产环境上线",
                },
                {"segment_id": "seg_0000000000000002", "text": "使用 Java 开发服务"},
            ]
        },
    )


def test_confirmation_only_review_reuses_parsed_evidence_profile() -> None:
    """纯确认没有实际修改经历时，必须复用解析阶段已成功的证据档案。"""

    active = _run_skill(
        row_id="active",
        name="Python",
        canonical_skill_id="skill_python",
    )
    review = SimpleNamespace(
        profile_overrides={
            # 纯确认也会留下 confirm 补丁，但没有改动任何经历内容。
            "projects": {"proj_0": {"action": "confirm", "value": ""}},
            "fields": {"candidate_name": {"action": "confirm", "value": ""}},
        },
        status=ResumeReviewStatus.CONFIRMED.value,
        revision=6,
    )
    service, resume_repository, _ = _snapshot_service(skills=[active], review=review)
    resume_repository.get_candidate_evidence_run = AsyncMock(
        return_value=CandidateEvidenceBuildRun(
            evidence_run_id="evidence_original",
            resume_parse_run_id="rprun_confirmed",
            status="succeeded",
            builder_version=CANDIDATE_EVIDENCE_BUILDER_VERSION,
            warnings=[],
        )
    )
    parsed_profile = _parsed_evidence_profile()
    parse_run = _evidence_parse_run()

    with patch("artifex.matching.service.build_candidate_evidence_profile") as rebuild:
        snapshot = asyncio.run(
            service._load_resume_candidate_snapshot(
                parse_run,
                all_job_skill_ids={"skill_python"},
            )
        )

    rebuild.assert_not_called()
    assert snapshot.evidence_run_id == "evidence_original"
    assert [item.episode_id for item in snapshot.evidence_profile.episodes] == [
        item["episode_id"] for item in parsed_profile["episodes"]
    ]
    assert snapshot.evidence_profile.capability_claims


def test_zero_episode_rebuild_falls_back_to_parsed_evidence_profile() -> None:
    """复核后重建把成功证据归零时必须回退，而不是静默显示证据不足。"""

    active = _run_skill(
        row_id="active",
        name="Python",
        canonical_skill_id="skill_python",
    )
    review = SimpleNamespace(
        profile_overrides={
            "projects": {"proj_0": {"action": "update", "value": "订单平台"}}
        },
        status=ResumeReviewStatus.CONFIRMED.value,
        revision=7,
    )
    service, _, _ = _snapshot_service(skills=[active], review=review)
    parse_run = _evidence_parse_run()

    with patch(
        "artifex.matching.service.build_candidate_evidence_profile",
        return_value=_rebuilt_profile(),
    ) as rebuild:
        snapshot = asyncio.run(
            service._load_resume_candidate_snapshot(
                parse_run,
                all_job_skill_ids={"skill_python"},
            )
        )

    rebuild.assert_called_once()
    previous = rebuild.call_args.kwargs["previous_profile"]
    assert previous is not None and previous.episodes
    assert snapshot.evidence_profile.episodes == previous.episodes
    assert any("回退" in item for item in snapshot.evidence_profile.warnings)
    assert snapshot.evidence_run_id is None


def test_start_manual_entry_creates_editable_succeeded_pending_draft() -> None:
    service, repository, _, session = _resume_service()
    resume = Resume(
        resume_id="resume_failed",
        original_file_name="candidate.pdf",
        detected_content_type="application/pdf",
        file_size=42,
        file_sha256="a" * 64,
        object_key="resumes/resume_failed/source.pdf",
        workflow_disposition=ResumeWorkflowDisposition.ACTIVE.value,
    )
    failed_run = ResumeParseRun(
        parse_run_id="rprun_failed",
        resume_id=resume.resume_id,
        run_no=1,
        status=ResumeParseStatus.FAILED.value,
        attempt_count=1,
        stage=ResumeParseStage.FAILED.value,
        progress=Decimal("0.65"),
        completed_stages=[ResumeParseStage.QUEUED.value],
        stage_updated_at=NOW,
        state_version=4,
        skill_review_mode="auto",
        target_job_id=None,
        normalize_skills=True,
        hallucination_guard=True,
        request_variant="",
        trigger="upload",
        manual_retry_count=1,
        source_object_key=resume.object_key,
        source_file_name=resume.original_file_name,
        source_content_type=resume.detected_content_type,
        source_file_sha256=resume.file_sha256,
        source_file_size=resume.file_size,
        model_name="test-model",
        parser_version="resume-cleaner/1.0.0",
        prompt_version="1.0.0",
        schema_version="1.0.0",
        extractor_version="llm-resume-extractor/1.0.0",
        extraction_fingerprint="b" * 64,
        parsed_result=None,
        warnings=["解析失败"],
    )
    repository.get_for_update = AsyncMock(return_value=resume)
    repository.get_latest_run = AsyncMock(return_value=failed_run)
    session.scalar = AsyncMock(return_value=None)

    result = asyncio.run(service.start_manual_entry(resume.resume_id))

    draft_run = repository.add_parse_run.call_args.args[0]
    draft_review = session.add.call_args.args[0]
    assert isinstance(draft_run, ResumeParseRun)
    assert draft_run.status == ResumeParseStatus.SUCCEEDED.value
    assert draft_run.stage == ResumeParseStage.COMPLETED.value
    assert draft_run.progress == Decimal("1")
    assert draft_run.run_no == 2
    assert draft_run.parent_parse_run_id == failed_run.parse_run_id
    assert draft_run.parsed_result == {
        "schema_version": "1.0.0",
        "manual_entry": True,
        "education": [],
        "work_experience_years": 0.0,
        "work_experiences": [],
        "project_experiences": [],
        "evidence_profile": None,
        "skills": [],
        "overall_confidence": 0.0,
        "warnings": ["解析失败，已创建人工录入草稿"],
    }
    assert isinstance(draft_review, ResumeReview)
    assert draft_review.parse_run_id == draft_run.parse_run_id
    assert draft_review.status == ResumeReviewStatus.CONFIRMED.value
    assert draft_review.confirmation_source == "auto"
    assert draft_review.profile_overrides == {}
    assert result.talent_id == resume.resume_id
    assert result.parse_run_id == draft_run.parse_run_id
    assert result.status == ResumeWorkflowDisposition.MANUAL_ENTRY.value
    repository.flush.assert_awaited_once_with()


def test_review_field_overrides_materialize_effective_profile() -> None:
    profile = {
        "candidate_fields": {},
        "education": [],
        "work_experience_years": 1.0,
        "work_experiences": [],
    }
    review = SimpleNamespace(
        profile_overrides={
            "fields": {
                "candidate_name": {"action": "update", "value": "张三"},
                "years": {"action": "update", "value": "3.5 年"},
                "degree": {"action": "update", "value": "硕士"},
            },
            "experiences": {
                "manual_exp_1": {
                    "action": "add",
                    "origin": "manual",
                    "value": "甲公司 · 后端工程师",
                }
            },
            "educations": {
                "manual_edu_1": {
                    "action": "add",
                    "origin": "manual",
                    "value": "清华大学 · 计算机 · 硕士",
                }
            },
            "projects": {
                "manual_proj_1": {
                    "action": "add",
                    "origin": "manual",
                    "value": "技能图谱平台",
                }
            },
        },
        confirmed_target_ids=[],
    )

    effective = ResumeService._apply_profile_overrides(profile, review)

    assert effective["candidate_fields"]["name"] == {
        "value": "张三",
        "source": "manual_review",
    }
    assert effective["work_experience_years"] == 3.5
    assert effective["highest_degree"] == "硕士"
    assert effective["work_experiences"][0]["review_value"] == ("甲公司 · 后端工程师")
    assert effective["education"][0]["degree"] == "清华大学 · 计算机 · 硕士"
    assert effective["project_experiences"][0]["project_name"] == "技能图谱平台"


def test_add_manual_profile_item_is_persisted_in_review_overrides() -> None:
    service, repository, _, _ = _resume_service()
    run = SimpleNamespace(
        parse_run_id="rprun_manual",
        parsed_result=None,
        source_file_name="手工录入.pdf",
    )
    review = SimpleNamespace(
        profile_overrides={},
        status=ResumeReviewStatus.PENDING.value,
        revision=0,
        confirmed_target_ids=[],
        confirmation_source=None,
        confirmed_by_actor_id=None,
        confirmed_at=None,
        updated_by_actor_id=None,
        updated_at=NOW,
    )
    service._lock_reviewable = AsyncMock(return_value=(run, review))  # type: ignore[method-assign]
    service._pending_count = AsyncMock(return_value=0)  # type: ignore[method-assign]

    result = asyncio.run(
        service.add_review_profile_item(
            resume_id="resume_manual",
            target_type="education",
            value="清华大学 · 计算机 · 硕士",
            actor_id="actor_1",
        )
    )

    item_id, item = next(iter(review.profile_overrides["educations"].items()))
    assert item_id.startswith("manual_edu_")
    assert item == {
        "action": "add",
        "origin": "manual",
        "value": "清华大学 · 计算机 · 硕士",
    }
    assert result.review_revision == 1
    repository.flush.assert_awaited_once_with()


def test_add_manual_skill_rejects_blank_normalized_name_before_mutation() -> None:
    service, repository, _, session = _resume_service()
    service._lock_reviewable = AsyncMock()  # type: ignore[method-assign]

    with pytest.raises(ResumeInvalidStateError) as captured:
        asyncio.run(
            service.add_review_skill(
                resume_id="resume_manual",
                name=" \t\n ",
                level=None,
                evidence_text=None,
                actor_id="actor_1",
                expected_revision=7,
            )
        )

    assert captured.value.code == "INVALID_REVIEW_VALUE"
    assert "有效名称" in str(captured.value)
    service._lock_reviewable.assert_not_awaited()  # type: ignore[attr-defined]
    session.add.assert_not_called()
    repository.flush.assert_not_awaited()


def test_manual_entry_cannot_be_confirmed_without_name_and_skill() -> None:
    service, repository, _, session = _resume_service()
    run = SimpleNamespace(
        parse_run_id="rprun_manual",
        run_no=2,
        skill_review_mode="manual",
        parsed_result={},
    )
    review = SimpleNamespace(
        profile_overrides={},
        status=ResumeReviewStatus.PENDING.value,
        revision=0,
        confirmed_target_ids=[],
    )
    service._lock_reviewable = AsyncMock(return_value=(run, review))  # type: ignore[method-assign]
    service._pending_count = AsyncMock(return_value=0)  # type: ignore[method-assign]
    session.scalar = AsyncMock(return_value=0)

    with pytest.raises(ResumeInvalidStateError) as captured:
        asyncio.run(service.confirm(resume_id="resume_manual", actor_id="actor_1"))

    assert captured.value.code == "MANUAL_ENTRY_INCOMPLETE"
    repository.flush.assert_not_awaited()


def test_manual_entry_can_be_confirmed_with_name_and_education() -> None:
    service, repository, _, session = _resume_service()
    run = SimpleNamespace(
        parse_run_id="rprun_manual",
        run_no=2,
        skill_review_mode="manual",
        parsed_result={
            "education": [],
            "work_experience_years": 0.0,
            "work_experiences": [],
            "project_experiences": [],
        },
    )
    review = SimpleNamespace(
        profile_overrides={
            "fields": {"candidate_name": {"action": "update", "value": "张三"}},
            "educations": {
                "manual_edu_1": {
                    "action": "add",
                    "origin": "manual",
                    "value": "清华大学 · 硕士",
                }
            },
        },
        status=ResumeReviewStatus.PENDING.value,
        revision=1,
        confirmed_target_ids=[],
        confirmation_source=None,
        confirmed_by_actor_id=None,
        confirmed_at=None,
        updated_by_actor_id=None,
        updated_at=NOW,
    )
    service._lock_reviewable = AsyncMock(return_value=(run, review))  # type: ignore[method-assign]
    service._pending_count = AsyncMock(return_value=0)  # type: ignore[method-assign]
    session.scalar = AsyncMock(return_value=0)

    result = asyncio.run(service.confirm(resume_id="resume_manual", actor_id="actor_1"))

    assert result.talent_id == "resume_manual"
    assert review.status == ResumeReviewStatus.CONFIRMED.value
    assert review.confirmation_source == "manual"
    repository.flush.assert_awaited_once_with()


def test_resume_delete_rejects_resume_with_match_history() -> None:
    service, repository, storage, session = _resume_service()
    resume = Resume(
        resume_id="resume_matched",
        original_file_name="candidate.txt",
        detected_content_type="text/plain",
        file_size=10,
        file_sha256="a" * 64,
        object_key="resumes/resume_matched/source.txt",
    )
    repository.get_for_update = AsyncMock(return_value=resume)
    repository.hard_delete = AsyncMock()
    session.scalar = AsyncMock(return_value="match_1")
    session.scalars = AsyncMock()

    with pytest.raises(ResumeInvalidStateError) as raised:
        asyncio.run(service.delete(resume.resume_id))

    assert raised.value.code == "RESUME_HAS_MATCH_HISTORY"
    assert "匹配审计记录" in str(raised.value)
    repository.hard_delete.assert_not_awaited()
    session.scalars.assert_not_awaited()
    session.add.assert_not_called()
    storage.delete.assert_not_awaited()
