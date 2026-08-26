from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

import artifex.agent.tools.career as career_module
import artifex.agent.tools.catalog as catalog_module
import artifex.agent.tools.graph_reads as graph_module
import artifex.agent.tools.intelligence as intelligence_module
import artifex.agent.tools.operations as operations_module
from artifex.agent.contracts import (
    DecisionSource,
    RiskLevel,
    SideEffectKind,
    SupervisionMode,
    ToolConcurrency,
    ToolExecutionContext,
    VersionedRef,
)
from artifex.agent.runtime import F1B_TOOL_REGISTRY
from artifex.agent.security.manifests import (
    default_manifests,
    validate_manifest_alignment,
)
from artifex.agent.tools.career import (
    LEARNING_PATH_GET_TOOL,
    MATCH_SEARCH_TOOL,
    RECOMMENDATION_GET_TOOL,
    RESUME_PROFILE_GET_TOOL,
    GetLearningPathToolInput,
    GetRecommendationToolInput,
    GetResumeProfileToolInput,
    LearningPathGetHandler,
    MatchSearchHandler,
    MatchSearchToolInput,
    RecommendationGetHandler,
    ResumeProfileGetHandler,
)
from artifex.agent.tools.catalog import (
    FIELD_SEARCH_TOOL,
    SKILL_SEARCH_TOOL,
    FieldSearchHandler,
    SearchFieldsToolInput,
    SearchSkillsToolInput,
    SkillSearchHandler,
)
from artifex.agent.tools.graph_reads import (
    FIELD_GRAPH_GET_TOOL,
    JOB_GRAPH_GET_TOOL,
    FieldGraphGetHandler,
    GetFieldGraphToolInput,
    GetJobGraphToolInput,
    JobGraphGetHandler,
)
from artifex.agent.tools.intelligence import (
    ECOSYSTEM_TRENDS_TOOL,
    JOB_EVOLUTION_GET_TOOL,
    JOB_QUALITY_GET_TOOL,
    JOB_STATUS_GET_TOOL,
    EcosystemTrendHandler,
    EcosystemTrendToolInput,
    JobEvolutionGetHandler,
    JobQualityGetHandler,
    JobStatusGetHandler,
    PublishedJobToolInput,
)
from artifex.agent.tools.operations import (
    EVALUATION_GET_TOOL,
    IMPORT_STATUS_TOOL,
    SOURCE_DISCOVERY_RUNS_TOOL,
    EvaluationGetHandler,
    GetEvaluationToolInput,
    ImportStatusHandler,
    ImportStatusToolInput,
    SourceDiscoveryRunsHandler,
    SourceDiscoveryRunsToolInput,
)
from artifex.identity.permissions import Permission
from artifex.models.enums import ReviewStatus
from artifex.ontology.field_service import OccupationFieldNotFoundError
from artifex.storage.postgres.fields import OccupationFieldRepository
from artifex.storage.postgres.skills import SkillRepository
from artifex.storage.postgres.workspace_scope import get_workspace_scope


NOW = datetime(2026, 8, 26, 12, tzinfo=UTC)
READ_TOOLS = (
    SKILL_SEARCH_TOOL,
    FIELD_SEARCH_TOOL,
    IMPORT_STATUS_TOOL,
    SOURCE_DISCOVERY_RUNS_TOOL,
    EVALUATION_GET_TOOL,
    MATCH_SEARCH_TOOL,
    RECOMMENDATION_GET_TOOL,
    LEARNING_PATH_GET_TOOL,
    RESUME_PROFILE_GET_TOOL,
    JOB_QUALITY_GET_TOOL,
    JOB_STATUS_GET_TOOL,
    JOB_EVOLUTION_GET_TOOL,
    ECOSYSTEM_TRENDS_TOOL,
    JOB_GRAPH_GET_TOOL,
    FIELD_GRAPH_GET_TOOL,
)


class _Session:
    def __init__(self) -> None:
        self.info: dict[str, object] = {}
        self.rollback_count = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None

    async def rollback(self) -> None:
        self.rollback_count += 1


@pytest.mark.parametrize("tool", READ_TOOLS, ids=lambda tool: tool.spec.name)
def test_extended_business_tools_have_exact_scoped_read_only_contract(tool) -> None:
    contract = tool.spec.contract
    manifest = default_manifests()[contract.name]

    assert contract.version == "1"
    assert contract.risk_level is RiskLevel.R1
    assert contract.side_effect_kind is SideEffectKind.NONE
    assert contract.concurrency is ToolConcurrency.PARALLEL_READ
    assert contract.allowed_decision_sources == ()
    assert manifest.default_risk is contract.risk_level
    assert manifest.persistent_side_effect is False
    assert manifest.approval_required is False
    assert manifest.read_resources
    assert manifest.write_resources == frozenset()
    assert F1B_TOOL_REGISTRY.resolve(contract.name, "1").spec.digest == tool.spec.digest


def test_security_manifest_alignment_rejects_missing_or_drifted_contracts() -> None:
    manifests = default_manifests()
    all_tools = tuple(
        F1B_TOOL_REGISTRY.resolve(name, "1")
        for name in sorted(manifests)
    )
    validate_manifest_alignment(all_tools, manifests)

    missing = dict(manifests)
    del missing["skills.search"]
    with pytest.raises(ValueError, match="no security manifest"):
        validate_manifest_alignment(all_tools, missing)

    drifted = dict(manifests)
    drifted["skills.search"] = manifests["skills.search"].model_copy(
        update={"default_risk": RiskLevel.R0}
    )
    with pytest.raises(ValueError, match="security risk"):
        validate_manifest_alignment(all_tools, drifted)


def test_skill_search_resolves_registered_aliases_without_internal_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    skill = SimpleNamespace(
        skill_id="skill_python",
        name="Python",
        category="software_development",
        status="published",
        description="private implementation note",
    )
    repository = SimpleNamespace(
        list_skills=AsyncMock(
            return_value=SimpleNamespace(
                items=(SimpleNamespace(skill=skill, aliases=("py", "Python3")),),
                total=1,
                has_next=False,
            )
        )
    )
    monkeypatch.setattr(catalog_module, "SkillRepository", lambda _: repository)

    result = asyncio.run(
        SkillSearchHandler(lambda: session).invoke(
            SearchSkillsToolInput(name_query="PY", limit=5),
            context=_context(),
        )
    )

    assert result.items[0].aliases == ("py", "Python3")
    assert "private implementation note" not in result.model_dump_json()
    assert get_workspace_scope(session) == "workspace_1"
    assert session.rollback_count == 1
    repository.list_skills.assert_awaited_once_with(
        page=1,
        page_size=5,
        keyword="py",
        category=None,
        status="published",
    )


def test_skill_repository_fuzzy_search_queries_canonical_names_and_aliases() -> None:
    session = MagicMock()
    session.scalar = AsyncMock(return_value=0)
    scalar_result = MagicMock()
    scalar_result.unique.return_value.all.return_value = []
    session.scalars = AsyncMock(return_value=scalar_result)

    result = asyncio.run(
        SkillRepository(session).list_skills(
            page=1,
            page_size=10,
            keyword="py",
            category=None,
            status="published",
        )
    )

    count_query = str(
        session.scalar.await_args.args[0].compile(dialect=postgresql.dialect())
    )
    item_query = str(
        session.scalars.await_args.args[0].compile(dialect=postgresql.dialect())
    )
    assert result.total == 0
    for query in (count_query, item_query):
        assert "skills.name ILIKE" in query
        assert "skills.normalized_name ILIKE" in query
        assert "EXISTS" in query
        assert "skill_aliases.alias ILIKE" in query
        assert "skill_aliases.normalized_alias ILIKE" in query
        assert "skill_aliases.skill_id = skills.skill_id" in query
        assert "skill_aliases.workspace_id = skills.workspace_id" in query


def test_field_search_applies_fuzzy_name_filter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    repository = SimpleNamespace(
        list=AsyncMock(
            return_value=(
                [
                    SimpleNamespace(
                        code="artificial_intelligence",
                        display_name="人工智能",
                        description="private internal notes",
                        status="published",
                    )
                ],
                1,
            )
        )
    )
    monkeypatch.setattr(
        catalog_module,
        "OccupationFieldRepository",
        lambda _: repository,
    )

    result = asyncio.run(
        FieldSearchHandler(lambda: session).invoke(
            SearchFieldsToolInput(name_query="智能", limit=6),
            context=_context(),
        )
    )

    assert result.items[0].display_name == "人工智能"
    assert "private internal notes" not in result.model_dump_json()
    repository.list.assert_awaited_once_with(
        page=1,
        page_size=6,
        status=ReviewStatus.PUBLISHED,
        keyword="智能",
    )
    assert session.rollback_count == 1


def test_field_repository_fuzzy_search_queries_both_code_and_display_name() -> None:
    session = MagicMock()
    session.scalar = AsyncMock(return_value=0)
    scalar_result = MagicMock()
    scalar_result.all.return_value = []
    session.scalars = AsyncMock(return_value=scalar_result)

    result, total = asyncio.run(
        OccupationFieldRepository(session).list(
            page=1,
            page_size=10,
            status=ReviewStatus.PUBLISHED,
            keyword="安全",
        )
    )

    count_query = str(
        session.scalar.await_args.args[0].compile(dialect=postgresql.dialect())
    )
    item_query = str(
        session.scalars.await_args.args[0].compile(dialect=postgresql.dialect())
    )
    assert result == []
    assert total == 0
    for query in (count_query, item_query):
        assert "occupation_fields.code ILIKE" in query
        assert "occupation_fields.display_name ILIKE" in query
        assert "occupation_fields.status" in query


def test_exact_import_status_rejects_cross_workspace_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    repository = SimpleNamespace(
        get=AsyncMock(
            return_value=SimpleNamespace(
                task_id="task_private",
                workspace_id="workspace_other",
                source_id="src_other",
                status="running",
            )
        ),
        pending_item_counts=AsyncMock(),
    )
    monkeypatch.setattr(operations_module, "ImportTaskRepository", lambda _: repository)

    result = asyncio.run(
        ImportStatusHandler(lambda: session).invoke(
            ImportStatusToolInput(task_id="task_private"),
            context=_context(),
        )
    )

    assert result.total == 0
    assert result.items == ()
    repository.pending_item_counts.assert_not_awaited()
    assert session.rollback_count == 1


def test_import_status_reports_actual_counts_without_jd_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    task = SimpleNamespace(
        workspace_id="workspace_1",
        task_id="task_import_1",
        source_id="src_1",
        status="running",
        progress=0.5,
        accepted_count=8,
        rejected_count=1,
        processed_count=4,
        failed_count=1,
        updated_at=NOW,
        raw_jd="private JD body",
    )
    repository = SimpleNamespace(
        get=AsyncMock(return_value=task),
        pending_item_counts=AsyncMock(return_value={"task_import_1": 3}),
    )
    monkeypatch.setattr(operations_module, "ImportTaskRepository", lambda _: repository)

    result = asyncio.run(
        ImportStatusHandler(lambda: session).invoke(
            ImportStatusToolInput(task_id="task_import_1"),
            context=_context(),
        )
    )

    assert result.items[0].progress == 0.5
    assert result.items[0].pending_count == 3
    assert result.items[0].failed_count == 1
    assert "private JD body" not in result.model_dump_json()


def test_source_discovery_runs_only_return_safe_execution_counters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    record = SimpleNamespace(
        run_id="run_discovery_1",
        source_id="src_1",
        run_type="incremental",
        status="running",
        pages_fetched=3,
        items_discovered=7,
        new_candidates=4,
        new_jobs_created=2,
        failed_items=1,
        candidate_processing_complete=False,
        updated_at=NOW,
        error_summary="private endpoint and credentials",
    )
    service = SimpleNamespace(get_run=AsyncMock(return_value=record))
    monkeypatch.setattr(
        operations_module,
        "SourceDiscoveryService",
        lambda *_: service,
    )

    result = asyncio.run(
        SourceDiscoveryRunsHandler(lambda: session).invoke(
            SourceDiscoveryRunsToolInput(run_id="run_discovery_1"),
            context=_context(),
        )
    )

    assert result.items[0].new_candidates == 4
    assert result.items[0].candidate_processing_complete is False
    assert "credentials" not in result.model_dump_json()


def test_evaluation_get_filters_non_finite_and_private_metrics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    record = SimpleNamespace(
        run_id="eval_1",
        dataset_id="dataset_1",
        evaluation_type="skill_extraction",
        status="succeeded",
        primary_metric="f1",
        metrics={"f1": 0.92, "broken": float("nan"), "flag": True},
        sample_count=18,
        passed=True,
        finished_at=NOW,
        notes="private candidate evidence",
    )
    repository = SimpleNamespace(get_run=AsyncMock(return_value=record))
    monkeypatch.setattr(operations_module, "EvaluationRepository", lambda _: repository)

    result = asyncio.run(
        EvaluationGetHandler(lambda: session).invoke(
            GetEvaluationToolInput(run_id="eval_1"),
            context=_context(),
        )
    )

    assert result.metrics == {"f1": 0.92}
    assert result.sample_count == 18
    assert "candidate evidence" not in result.model_dump_json()
    repository.get_run.assert_awaited_once_with(
        workspace_id="workspace_1",
        run_id="eval_1",
    )


def test_match_search_rejects_cross_workspace_and_candidate_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    match = SimpleNamespace(
        match_id="match_1",
        workspace_id="workspace_1",
        archived_at=None,
        target_job_id="job_1",
        resume_id="resume_1",
        status="succeeded",
        overall_score=0.81,
        matched_skills=[{"name": "Python"}],
        missing_skills=[{"name": "Go"}, {"name": "Rust"}],
        created_at=NOW,
        candidate_name="private candidate name",
        evidence_report={"raw_resume": "private resume text"},
    )
    repository = SimpleNamespace(get_match_by_id=AsyncMock(return_value=match))
    monkeypatch.setattr(career_module, "MatchingRepository", lambda _: repository)

    result = asyncio.run(
        MatchSearchHandler(lambda: session).invoke(
            MatchSearchToolInput(match_id="match_1"),
            context=_context(),
        )
    )

    assert result.items[0].overall_score == 0.81
    assert result.items[0].missing_skill_count == 2
    assert "candidate name" not in result.model_dump_json()
    assert "resume text" not in result.model_dump_json()

    match.workspace_id = "workspace_other"
    rejected = asyncio.run(
        MatchSearchHandler(lambda: session).invoke(
            MatchSearchToolInput(match_id="match_1"),
            context=_context(),
        )
    )
    assert rejected.items == ()


@pytest.mark.parametrize(
    ("model", "values"),
    [
        (GetRecommendationToolInput, {}),
        (
            GetRecommendationToolInput,
            {"recommendation_id": "rec_1", "match_id": "match_1"},
        ),
        (GetLearningPathToolInput, {}),
        (
            GetLearningPathToolInput,
            {"learning_path_id": "path_1", "match_id": "match_1"},
        ),
    ],
)
def test_career_detail_tools_require_exactly_one_real_identifier(model, values) -> None:
    with pytest.raises(ValidationError, match="exactly one"):
        model.model_validate(values)


def test_recommendations_redact_reason_evidence_and_planning_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    recommendation = SimpleNamespace(
        recommendation_id="rec_1",
        match_id="match_1",
        created_at=NOW,
        planning_metadata={"private": "candidate phone"},
        items=[
            SimpleNamespace(
                title="补强 Python 项目经验",
                priority="high",
                score=0.88,
                suggested_actions=["完成一个 API 项目", "编写测试"],
                reason="private resume excerpt",
                evidence_ids=["evidence_private"],
            )
        ],
    )
    repository = SimpleNamespace(
        get_latest_recommendation_by_match=AsyncMock(return_value=recommendation)
    )
    monkeypatch.setattr(career_module, "MatchingRepository", lambda _: repository)

    result = asyncio.run(
        RecommendationGetHandler(lambda: session).invoke(
            GetRecommendationToolInput(match_id="match_1"),
            context=_context(),
        )
    )

    assert result.found is True
    assert result.items[0].suggested_actions == ("完成一个 API 项目", "编写测试")
    assert "private" not in result.model_dump_json()
    assert "evidence" not in result.model_dump_json()


def test_learning_paths_use_latest_persisted_progress_without_notes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    path = SimpleNamespace(
        learning_path_id="path_1",
        match_id="match_1",
        total_weeks=8,
        weekly_hours=6,
        created_at=NOW,
        steps=[
            SimpleNamespace(
                step_order=1,
                title="学习 Python",
                target_skills=["Python"],
                estimated_weeks=3,
                weekly_hours=6,
                deliverable="private project evidence",
            ),
            SimpleNamespace(
                step_order=2,
                title="实现 API",
                target_skills=["FastAPI"],
                estimated_weeks=5,
                weekly_hours=6,
                deliverable="private project notes",
            ),
        ],
    )
    repository = SimpleNamespace(
        get_latest_learning_path_by_match=AsyncMock(return_value=path),
        list_learning_path_progress_events=AsyncMock(
            return_value=[
                SimpleNamespace(
                    event=SimpleNamespace(
                        step_order=1,
                        status="completed",
                        note="private candidate note",
                    )
                )
            ]
        ),
    )
    monkeypatch.setattr(career_module, "MatchingRepository", lambda _: repository)

    result = asyncio.run(
        LearningPathGetHandler(lambda: session).invoke(
            GetLearningPathToolInput(match_id="match_1"),
            context=_context(),
        )
    )

    assert result.completed_steps == 1
    assert result.steps[0].status == "completed"
    assert result.steps[1].status == "not_started"
    assert "private" not in result.model_dump_json()


def test_resume_profile_discloses_structured_skills_not_raw_resume(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    resume = SimpleNamespace(
        workspace_id="workspace_1",
        resume_id="resume_1",
        original_file_name="engineer.pdf",
    )
    run = SimpleNamespace(
        workspace_id="workspace_1",
        parse_run_id="parse_1",
        overall_confidence=0.9,
        parsed_result={"phone": "13800138000", "raw_text": "private resume"},
    )
    repository = SimpleNamespace(
        get_active=AsyncMock(return_value=resume),
        get_latest_succeeded_run=AsyncMock(return_value=run),
        list_run_skills=AsyncMock(
            return_value=[
                SimpleNamespace(
                    extracted_name="Python",
                    extracted_category="software_development",
                    level="advanced",
                    confidence=0.95,
                    evidence_segment_ids=["private_evidence"],
                )
            ]
        ),
    )
    monkeypatch.setattr(career_module, "ResumeRepository", lambda _: repository)

    result = asyncio.run(
        ResumeProfileGetHandler(lambda: session).invoke(
            GetResumeProfileToolInput(resume_id="resume_1"),
            context=_context(),
        )
    )

    assert result.skills[0].skill_name == "Python"
    assert result.overall_confidence == 0.9
    assert "13800138000" not in result.model_dump_json()
    assert "private" not in result.model_dump_json()


def test_job_quality_returns_five_dimensions_without_llm_or_raw_jd(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    detail = _job_detail()
    evaluation = SimpleNamespace(
        workspace_id="workspace_1",
        score_status="scored",
        data_record_score=90,
        content_quality_score=88,
        extraction_evidence_score=86,
        temporal_score=84,
        content_independence_score=82,
        jd_snapshot_quality_score=87,
        jd_overall_score=86,
        graph_eligibility=True,
        allow_formal_graph_publish=True,
        score_as_of=NOW,
        valid_until=None,
        llm_assessment={"private": "raw resume text"},
        raw_response={"secret": "provider key"},
    )
    monkeypatch.setattr(
        intelligence_module,
        "JobRepository",
        lambda _: SimpleNamespace(get_published_version_detail=AsyncMock(return_value=detail)),
    )
    monkeypatch.setattr(
        intelligence_module,
        "JobQualityEvaluationRepository",
        lambda _: SimpleNamespace(
            get_latest_for_job_version=AsyncMock(return_value=evaluation)
        ),
    )

    result = asyncio.run(
        JobQualityGetHandler(lambda: session).invoke(
            PublishedJobToolInput(job_id="job_1"),
            context=_context(),
        )
    )

    assert result.overall_score == 86
    assert result.content_independence_score == 82
    assert result.graph_eligible is True
    assert "private" not in result.model_dump_json()
    assert "provider key" not in result.model_dump_json()


def test_job_status_preserves_unknown_without_source_url_or_evidence_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    detail = _job_detail()
    evaluation = SimpleNamespace(workspace_id="workspace_1", raw_posting_id="raw_1")
    observation = SimpleNamespace(
        workspace_id="workspace_1",
        observed_status="unknown",
        evidence_type="http_state",
        observation_origin="realtime",
        confidence=0.4,
        observed_at=NOW,
        evidence_payload={"url": "https://private.example/secret"},
    )
    monkeypatch.setattr(
        intelligence_module,
        "JobRepository",
        lambda _: SimpleNamespace(get_published_version_detail=AsyncMock(return_value=detail)),
    )
    monkeypatch.setattr(
        intelligence_module,
        "JobQualityEvaluationRepository",
        lambda _: SimpleNamespace(get_latest_for_job_version=AsyncMock(return_value=evaluation)),
    )
    monkeypatch.setattr(
        intelligence_module,
        "JobStatusRepository",
        lambda _: SimpleNamespace(get_latest_observation=AsyncMock(return_value=observation)),
    )

    result = asyncio.run(
        JobStatusGetHandler(lambda: session).invoke(
            PublishedJobToolInput(job_id="job_1"),
            context=_context(),
        )
    )

    assert result.observed_status == "unknown"
    assert "private.example" not in result.model_dump_json()
    assert "evidence_payload" not in result.model_dump()


def test_job_evolution_returns_sample_gates_without_candidate_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    detail = _job_detail()
    run = SimpleNamespace(
        evolution_id="evolution_1",
        job_id="job_1",
        job_name="后端工程师",
        status="needs_review",
        ready=False,
        baseline_start=date(2026, 1, 1),
        baseline_end=date(2026, 3, 31),
        current_start=date(2026, 4, 1),
        current_end=date(2026, 6, 30),
        diagnostics={
            "baseline_selected_count": 1,
            "current_selected_count": 2,
            "reason_codes": ["baseline_sample_low"],
            "raw_evidence": "private job description",
        },
        candidates=(
            SimpleNamespace(
                candidate_id="candidate_1",
                item_type="skill",
                name="Python",
                requirement_level="required",
                trend_state="emerging",
                confidence=0.8,
                publishable=False,
                decision="pending",
                payload={"private": "raw candidate evidence"},
            ),
        ),
        applied_profile_version_id=None,
        created_at=NOW,
    )
    monkeypatch.setattr(
        intelligence_module,
        "JobRepository",
        lambda _: SimpleNamespace(get_published_version_detail=AsyncMock(return_value=detail)),
    )
    monkeypatch.setattr(
        intelligence_module,
        "JobEvolutionService",
        lambda *_: SimpleNamespace(get_latest=AsyncMock(return_value=run)),
    )

    result = asyncio.run(
        JobEvolutionGetHandler(lambda: session).invoke(
            PublishedJobToolInput(job_id="job_1"),
            context=_context(),
        )
    )

    assert result.ready is False
    assert result.reason_codes == ("baseline_sample_low",)
    assert result.diagnostics == {
        "baseline_selected_count": 1,
        "current_selected_count": 2,
    }
    assert "raw candidate evidence" not in result.model_dump_json()
    assert "job description" not in result.model_dump_json()


def test_ecosystem_trends_match_aliases_without_evidence_identifiers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    scan = SimpleNamespace(scan_run_id="scan_1", status="succeeded", finished_at=NOW)
    signal = SimpleNamespace(
        topic_id="topic_1",
        topic_name="LangGraph",
        capability_name="智能体编排",
        canonical_name="LangGraph",
        aliases=("agent graph",),
        lifecycle_state="rising",
        momentum=0.76,
        confidence=0.88,
        independent_event_count=4,
        source_count=3,
        source_types=("github", "technical_community"),
        last_seen_at=NOW,
        evidence_ids=("private_evidence",),
    )
    repository = SimpleNamespace(
        latest_scan_run=AsyncMock(return_value=scan),
        search_signals=AsyncMock(return_value=((signal,), 1)),
    )
    monkeypatch.setattr(
        intelligence_module,
        "EcosystemTrendRepository",
        lambda _: repository,
    )

    result = asyncio.run(
        EcosystemTrendHandler(lambda: session).invoke(
            EcosystemTrendToolInput(name_query="agent graph"),
            context=_context(),
        )
    )

    assert result.total == 1
    assert result.items[0].independent_event_count == 4
    assert "private_evidence" not in result.model_dump_json()
    repository.search_signals.assert_awaited_once_with(
        scan_run_id="scan_1",
        lifecycle_state=None,
        name_query="agent graph",
        limit=10,
    )


def test_job_graph_reads_only_published_workspace_skills(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    detail = _job_detail(
        skills=[
            _skill_relation("skill_python", "Python", "published"),
            _skill_relation("skill_private", "Private", "draft"),
        ]
    )
    monkeypatch.setattr(
        graph_module,
        "JobRepository",
        lambda _: SimpleNamespace(get_published_version_detail=AsyncMock(return_value=detail)),
    )

    result = asyncio.run(
        JobGraphGetHandler(lambda: session).invoke(
            GetJobGraphToolInput(job_id="job_1"),
            context=_context(),
        )
    )

    assert result.job_version_id == "jobv_1"
    assert result.total_skills == 1
    assert result.skills[0].skill_name == "Python"
    assert result.skills[0].evidence_count == 2
    assert "evidence_private" not in result.model_dump_json()


def test_field_graph_rejects_unpublished_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    service = SimpleNamespace(
        get=AsyncMock(
            return_value=SimpleNamespace(
                code="software",
                display_name="软件开发",
                status="draft",
            )
        )
    )
    monkeypatch.setattr(
        graph_module,
        "OccupationFieldService",
        lambda *_: service,
    )

    result = asyncio.run(
        FieldGraphGetHandler(lambda: session).invoke(
            GetFieldGraphToolInput(field_code="software"),
            context=_context(),
        )
    )

    assert result.found is False
    assert result.jobs == ()


def test_field_graph_batches_published_jobs_and_skills(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    field_service = SimpleNamespace(
        get=AsyncMock(
            return_value=SimpleNamespace(
                code="software",
                display_name="软件开发",
                status="published",
            )
        )
    )
    jobs = [
        SimpleNamespace(
            job_id="job_1",
            job_version_id="jobv_1",
            job_name="后端工程师",
            level="senior",
        ),
        SimpleNamespace(
            job_id="job_2",
            job_version_id="jobv_2",
            job_name="平台工程师",
            level="intermediate",
        ),
    ]
    skill_rows = (
        SimpleNamespace(
            job_version_id="jobv_1",
            skill_name="Python",
            total_count=3,
        ),
        SimpleNamespace(
            job_version_id="jobv_1",
            skill_name="PostgreSQL",
            total_count=3,
        ),
        SimpleNamespace(
            job_version_id="jobv_2",
            skill_name="Kubernetes",
            total_count=1,
        ),
    )
    repository = SimpleNamespace(
        list_published_field_jobs=AsyncMock(return_value=(jobs, 4)),
        list_search_skills=AsyncMock(return_value=skill_rows),
    )
    monkeypatch.setattr(
        graph_module,
        "OccupationFieldService",
        lambda *_: field_service,
    )
    monkeypatch.setattr(graph_module, "JobRepository", lambda _: repository)

    result = asyncio.run(
        FieldGraphGetHandler(lambda: session).invoke(
            GetFieldGraphToolInput(
                field_code="software",
                job_limit=2,
                skills_per_job=2,
            ),
            context=_context(),
        )
    )

    assert result.found is True
    assert result.total_jobs == 4
    assert result.jobs_truncated is True
    assert result.jobs[0].skill_names == ("Python", "PostgreSQL")
    assert result.jobs[0].total_skills == 3
    repository.list_published_field_jobs.assert_awaited_once_with(
        field_code="software",
        limit=2,
    )
    repository.list_search_skills.assert_awaited_once_with(
        ("jobv_1", "jobv_2"),
        per_job_limit=2,
    )


def test_field_graph_missing_reference_rolls_back_cleanly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    service = SimpleNamespace(
        get=AsyncMock(side_effect=OccupationFieldNotFoundError("software"))
    )
    monkeypatch.setattr(
        graph_module,
        "OccupationFieldService",
        lambda *_: service,
    )

    result = asyncio.run(
        FieldGraphGetHandler(lambda: session).invoke(
            GetFieldGraphToolInput(field_code="software"),
            context=_context(),
        )
    )

    assert result.found is False
    assert session.rollback_count == 1


def test_workspace_read_handler_rolls_back_provider_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _Session()
    repository = SimpleNamespace(get_run=AsyncMock(side_effect=RuntimeError("db down")))
    monkeypatch.setattr(operations_module, "EvaluationRepository", lambda _: repository)

    with pytest.raises(RuntimeError, match="db down"):
        asyncio.run(
            EvaluationGetHandler(lambda: session).invoke(
                GetEvaluationToolInput(run_id="eval_1"),
                context=_context(),
            )
        )

    assert session.rollback_count == 1


def _context() -> ToolExecutionContext:
    return ToolExecutionContext(
        run_id="run_1",
        authorization_snapshot_ref=VersionedRef(id="authz_1", revision=1),
        workspace_id="workspace_1",
        actor_id="user_1",
        purpose="查询受控业务投影",
        mode=SupervisionMode.ASK_ME,
        permissions=tuple(Permission),
        enabled_decision_sources=(DecisionSource.HUMAN,),
        maximum_tool_risk=RiskLevel.R2,
    )


def _job_detail(*, skills: list[object] | None = None):
    return SimpleNamespace(
        job=SimpleNamespace(
            job_id="job_1",
            workspace_id="workspace_1",
            field="software",
            level="senior",
        ),
        version=SimpleNamespace(
            job_version_id="jobv_1",
            workspace_id="workspace_1",
            job_name="后端工程师",
            skills=skills or [],
        ),
    )


def _skill_relation(skill_id: str, name: str, status: str):
    return SimpleNamespace(
        workspace_id="workspace_1",
        skill_id=skill_id,
        skill=SimpleNamespace(
            workspace_id="workspace_1",
            name=name,
            category="software_development",
            status=status,
        ),
        requirement_type="required",
        weight=0.8,
        confidence=0.9,
        evidences=["evidence_private", "evidence_secret"],
    )
