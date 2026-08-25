from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from artifex.agent.contracts import (
    DecisionSource,
    IdempotencyStrategy,
    ObservationStatus,
    ProposedToolCall,
    ReconciliationStrategy,
    RiskLevel,
    SideEffectKind,
    SupervisionMode,
    ToolConcurrency,
    ToolExecutionContext,
    VersionedRef,
)
from artifex.agent.permissions import ToolAdmissionService
from artifex.agent.tools import ToolCallPipeline, ToolRegistry
from artifex.agent.tools.jobs import (
    JOB_SEARCH_TOOL,
    JobSearchItem,
    JobSearchSkill,
    SearchJobsToolInput,
    SearchJobsToolOutput,
)
from artifex.agent.tools.spec import DeclaredRiskClassifier, RegisteredTool
from artifex.identity.permissions import Permission


_NOW = datetime(2026, 8, 22, 12, 0, tzinfo=UTC)


class _SearchHandler:
    async def invoke(self, value, *, context):
        assert value.name_query == "AI 工程"
        assert value.field_query == "人工智能"
        assert value.skill_names == ("Python",)
        assert context.workspace_id == "workspace_1"
        return _output()


def test_job_search_tool_freezes_read_only_safe_contract() -> None:
    contract = JOB_SEARCH_TOOL.spec.contract

    assert (JOB_SEARCH_TOOL.spec.name, JOB_SEARCH_TOOL.spec.version) == (
        "jobs.search",
        "1",
    )
    assert contract.risk_level is RiskLevel.R1
    assert contract.side_effect_kind is SideEffectKind.NONE
    assert contract.idempotency is IdempotencyStrategy.NONE
    assert contract.reconciliation is ReconciliationStrategy.NONE
    assert contract.concurrency is ToolConcurrency.PARALLEL_READ
    assert contract.required_permissions == (Permission.CATALOG_READ,)
    assert contract.allowed_decision_sources == ()


def test_job_search_input_requires_bounded_indexed_predicate() -> None:
    with pytest.raises(ValidationError, match="at least one"):
        SearchJobsToolInput()
    with pytest.raises(ValidationError, match="duplicates"):
        SearchJobsToolInput(skill_names=("Python", " python "))
    with pytest.raises(ValidationError):
        SearchJobsToolInput(name_query="A")
    with pytest.raises(ValidationError):
        SearchJobsToolInput(name_query="AI", limit=21)


def test_job_search_schema_explains_fuzzy_keywords_and_requires_search_filter() -> None:
    schema = SearchJobsToolInput.model_json_schema()
    properties = schema["properties"]

    assert "anyOf" in schema
    assert {"required": ["name_query"]} in schema["anyOf"]
    assert "模糊关键词" in properties["name_query"]["description"]
    assert "不要猜测" in properties["levels"]["description"]
    assert "Python" in str(properties["skill_names"]["examples"])


def test_job_search_executes_without_decision_and_returns_safe_projection() -> None:
    tool = RegisteredTool(
        spec=JOB_SEARCH_TOOL.spec,
        handler=_SearchHandler(),
        risk_classifier=DeclaredRiskClassifier(),
    )
    pipeline = ToolCallPipeline(
        ToolRegistry((tool,)),
        ToolAdmissionService(),
    )
    observation = asyncio.run(
        pipeline.execute(
            ProposedToolCall(
                call_id="call_job_search_1",
                tool_name="jobs.search",
                tool_version="1",
                arguments={
                    "name_query": "AI 工程",
                    "field_query": "人工智能",
                    "skill_names": ["Python"],
                },
            ),
            context=_context(),
        )
    )

    assert observation.status is ObservationStatus.SUCCEEDED
    assert observation.output is not None
    assert observation.output["items"][0]["job_version_id"] == "jobv_1"
    assert observation.output["query_backend"] == "neo4j_postgres"
    assert "evidence" not in str(observation.output).casefold()
    assert "内部备注" not in str(observation.output)


def test_job_search_output_is_bounded() -> None:
    payload = _output().model_dump(mode="json")
    item = _output().items[0]

    assert len(item.definition_excerpt) == 2_000
    assert item.definition_truncated is True
    assert len(item.core_responsibilities) == 8
    assert item.responsibilities_truncated is True
    assert len(item.required_skills) == 20
    assert item.skills_truncated is True
    assert "evidence_ids" not in str(payload)
    assert "note" not in str(payload)


def _output() -> SearchJobsToolOutput:
    skills = tuple(
        JobSearchSkill(
            skill_id=f"skill_{index}",
            skill_name=f"Skill {index}",
            requirement_type="required",
            weight=0.8,
            confidence=0.9,
            matched_filter=index == 0,
        )
        for index in range(20)
    )
    return SearchJobsToolOutput(
        items=(
            JobSearchItem(
                job_id="job_1",
                job_version_id="jobv_1",
                job_number="JOB-000001",
                job_name="AI 工程师",
                normalized_name="ai 工程师",
                field="artificial_intelligence",
                field_name="人工智能",
                level="senior",
                status="published",
                version=1,
                definition_excerpt="D" * 2_000,
                definition_truncated=True,
                confidence=0.9,
                core_responsibilities=tuple(f"职责 {index}" for index in range(8)),
                responsibility_count=9,
                responsibilities_truncated=True,
                application_scenarios=("AI 平台",),
                application_scenario_count=1,
                scenarios_truncated=False,
                required_skills=skills,
                preferred_skills=(),
                skill_count=21,
                skills_truncated=True,
                match_reasons=("name", "field", "skill"),
                updated_at=_NOW,
            ),
        ),
        has_more=False,
        query_backend="neo4j_postgres",
        unresolved_skill_ids=(),
        unresolved_skill_names=(),
        unresolved_field_codes=(),
    )


def _context() -> ToolExecutionContext:
    return ToolExecutionContext(
        run_id="run_1",
        authorization_snapshot_ref=VersionedRef(id="authz_1", revision=1),
        workspace_id="workspace_1",
        actor_id="user_1",
        purpose="查询岗位信息",
        mode=SupervisionMode.ASK_ME,
        permissions=(Permission.AGENT_RUN, Permission.CATALOG_READ),
        enabled_decision_sources=(DecisionSource.HUMAN,),
        maximum_tool_risk=RiskLevel.R2,
    )
