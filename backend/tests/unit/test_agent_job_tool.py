from __future__ import annotations

import asyncio
from datetime import UTC, datetime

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
    JOB_GET_TOOL,
    job_get_output,
)
from artifex.agent.tools.spec import DeclaredRiskClassifier, RegisteredTool
from artifex.identity.permissions import Permission
from artifex.ontology.job_service import JobDetailResult, JobSkillResult


_NOW = datetime(2026, 8, 20, 12, 0, tzinfo=UTC)


class _JobHandler:
    async def invoke(self, value, *, context):
        assert value.job_id == "job_1"
        assert context.workspace_id == "workspace_1"
        return job_get_output(_detail())


def test_job_get_tool_freezes_read_only_safe_contract() -> None:
    contract = JOB_GET_TOOL.spec.contract

    assert (JOB_GET_TOOL.spec.name, JOB_GET_TOOL.spec.version) == ("jobs.get", "1")
    assert contract.risk_level is RiskLevel.R1
    assert contract.side_effect_kind is SideEffectKind.NONE
    assert contract.idempotency is IdempotencyStrategy.NONE
    assert contract.reconciliation is ReconciliationStrategy.NONE
    assert contract.concurrency is ToolConcurrency.PARALLEL_READ
    assert contract.required_permissions == (Permission.CATALOG_READ,)
    assert contract.allowed_decision_sources == ()


def test_job_get_output_is_bounded_and_excludes_evidence_and_notes() -> None:
    output = job_get_output(_detail())
    payload = output.model_dump(mode="json")
    job = output.job

    assert output.found is True
    assert job is not None
    assert len(job.definition) == 4_000
    assert job.definition_truncated is True
    assert len(job.core_responsibilities) == 20
    assert job.responsibilities_truncated is True
    assert len(job.required_skills) == 100
    assert job.required_skill_count == 101
    assert job.skills_truncated is True
    assert "evidence_ids" not in str(payload)
    assert "note" not in str(payload)


def test_job_get_executes_without_decision_and_returns_safe_projection() -> None:
    tool = RegisteredTool(
        spec=JOB_GET_TOOL.spec,
        handler=_JobHandler(),
        risk_classifier=DeclaredRiskClassifier(),
    )
    pipeline = ToolCallPipeline(
        ToolRegistry((tool,)),
        ToolAdmissionService(),
    )
    observation = asyncio.run(
        pipeline.execute(
            ProposedToolCall(
                call_id="call_job_get_1",
                tool_name="jobs.get",
                tool_version="1",
                arguments={"job_id": "job_1"},
            ),
            context=_context(),
        )
    )

    assert observation.status is ObservationStatus.SUCCEEDED
    assert observation.output is not None
    assert observation.output["found"] is True
    assert observation.output["job"]["job_version_id"] == "jobv_1"


def _detail() -> JobDetailResult:
    required = [
        JobSkillResult(
            skill_id=f"skill_{index}",
            skill_name=f"Skill {index}",
            category="data_ai",
            category_name="数据与人工智能",
            weight=0.8,
            confidence=0.9,
            evidence_ids=[f"evidence_{index}"],
        )
        for index in range(101)
    ]
    return JobDetailResult(
        job_id="job_1",
        job_version_id="jobv_1",
        job_name="AI 工程师",
        normalized_name="ai_engineer",
        field="data_ai",
        field_name="数据与人工智能",
        level="senior",
        status="published",
        version=1,
        definition="D" * 4_001,
        confidence=0.9,
        review_status="published",
        change_reason=None,
        core_responsibilities=[f"职责 {index}" for index in range(21)],
        application_scenarios=["AI 平台"],
        required_skills=required,
        preferred_skills=[],
        created_at=_NOW,
        updated_at=_NOW,
        job_number="JOB-000001",
        note="不应出现在 Tool 输出中",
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
