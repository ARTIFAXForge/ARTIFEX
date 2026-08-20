from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from artifex.agent.contracts import (
    AgentPendingAction,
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
from artifex.agent.permissions import AutomaticToolDecisionService, ToolAdmissionService
from artifex.agent.tools import ToolCallPipeline, ToolRegistry
from artifex.agent.tools.graphs import (
    GenerateJobGraphToolInput,
    JOB_GRAPH_GENERATE_TOOL,
    job_graph_generate_resource_bindings,
    job_graph_generate_safe_summary,
    validate_current_job_graph_source,
    validate_job_graph_action_resources,
)
from artifex.identity.permissions import Permission
from artifex.models.job import Job, JobVersion, JobVersionSkill
from artifex.storage.postgres.jobs import JobDetailRow


_NOW = datetime(2026, 8, 20, 12, 0, tzinfo=UTC)
_DIGEST = "b" * 64


class _CapturingActionPort:
    def __init__(self) -> None:
        self.proposals = []

    async def propose(
        self,
        tool,
        value,
        call,
        *,
        context,
        risk,
        input_digest,
    ) -> AgentPendingAction:
        self.proposals.append((tool, value, call, context, risk, input_digest))
        return AgentPendingAction(
            action_id="agact_graph_1",
            action_version=1,
            action_digest=_DIGEST,
            invocation_id="aginv_graph_1",
            call_id=call.call_id,
            tool_name=call.tool_name,
            tool_version=call.tool_version,
            input_digest=input_digest,
            risk_level=risk.effective_risk,
            summary={"job_id": value.job_id},
        )

    async def execute(self, pending, decision, *, context):  # pragma: no cover
        del pending, decision, context
        raise AssertionError("proposal test must not execute the Tool")


def test_graph_generate_tool_freezes_queue_only_r2_contract() -> None:
    contract = JOB_GRAPH_GENERATE_TOOL.spec.contract

    assert (
        JOB_GRAPH_GENERATE_TOOL.spec.name,
        JOB_GRAPH_GENERATE_TOOL.spec.version,
    ) == ("graphs.generate_job", "1")
    assert contract.risk_level is RiskLevel.R2
    assert contract.impact_class == "job_graph_projection_enqueue"
    assert contract.side_effect_kind is SideEffectKind.LOCAL_TRANSACTION
    assert contract.idempotency is IdempotencyStrategy.INVOCATION_KEY
    assert contract.reconciliation is ReconciliationStrategy.LOOKUP_BY_IDEMPOTENCY_KEY
    assert contract.concurrency is ToolConcurrency.SERIAL
    assert contract.required_permissions == (Permission.KNOWLEDGE_REBUILD,)
    assert contract.allowed_decision_sources == (
        DecisionSource.AI,
        DecisionSource.HUMAN,
    )


def test_graph_generate_review_binds_exact_published_job_version() -> None:
    detail = _detail()
    summary = job_graph_generate_safe_summary(detail)
    bindings = job_graph_generate_resource_bindings(detail, summary)
    resources = validate_job_graph_action_resources(
        GenerateJobGraphToolInput(job_id="job_1"),
        bindings,
        summary,
    )

    assert resources.job_version_id == "jobv_1"
    assert summary["job_name"] == "AI 工程师"
    assert summary["skill_count"] == 1
    assert summary["effect"] == "queue_job_graph_projection"
    assert validate_current_job_graph_source(detail, resources, summary) is True

    detail.version.definition = "被并发修改的定义"
    assert validate_current_job_graph_source(detail, resources, summary) is False

    tampered = dict(summary)
    tampered["job_version_id"] = "jobv_other"
    with pytest.raises(ValueError, match="bind"):
        validate_job_graph_action_resources(
            GenerateJobGraphToolInput(job_id="job_1"),
            bindings,
            tampered,
        )


def test_graph_generate_pipeline_stops_at_human_decision() -> None:
    port = _CapturingActionPort()
    pipeline = ToolCallPipeline(
        ToolRegistry((JOB_GRAPH_GENERATE_TOOL,)),
        ToolAdmissionService(),
        port,
    )
    observation = asyncio.run(
        pipeline.execute(
            ProposedToolCall(
                call_id="call_graph_1",
                tool_name="graphs.generate_job",
                tool_version="1",
                arguments={"job_id": "job_1"},
            ),
            context=_context(),
        )
    )

    assert observation.status is ObservationStatus.WAITING_HUMAN
    assert observation.pending_action is not None
    assert len(port.proposals) == 1


@pytest.mark.parametrize(
    ("message", "allowed"),
    [
        ("帮我生成岗位 job_1 的知识图谱", True),
        ("重建这个职位图谱", True),
        ("please rebuild the job graph", True),
        ("不要生成图谱", False),
        ("如何构建知识图谱？", False),
        ("查询岗位图谱", False),
    ],
)
def test_graph_generate_requires_explicit_user_intent(
    message: str,
    allowed: bool,
) -> None:
    decision = AutomaticToolDecisionService().decide(
        JOB_GRAPH_GENERATE_TOOL,
        user_message=message,
    )
    assert decision.allowed is allowed


def _detail() -> JobDetailRow:
    job = Job(
        job_id="job_1",
        job_number="JOB-000001",
        identity_type="concept",
        normalized_name="ai_engineer",
        field="data_ai",
        level="senior",
        status="published",
        current_version=1,
        published_version=1,
        current_extraction_revision_id="exrev_1",
        extraction_revision_no=1,
        created_at=_NOW,
        updated_at=_NOW,
    )
    version = JobVersion(
        job_version_id="jobv_1",
        job_id="job_1",
        version=1,
        job_name="AI 工程师",
        definition="负责 AI 平台",
        confidence=Decimal("0.9"),
        review_status="published",
        published_at=_NOW,
    )
    relation = JobVersionSkill(
        job_version_skill_id="jobvskill_1",
        job_version_id="jobv_1",
        skill_id="skill_python",
        requirement_type="required",
        weight=Decimal("1"),
        confidence=Decimal("0.9"),
    )
    relation.evidences = []
    version.skills = [relation]
    return JobDetailRow(job=job, version=version)


def _context() -> ToolExecutionContext:
    return ToolExecutionContext(
        run_id="run_1",
        authorization_snapshot_ref=VersionedRef(id="authz_1", revision=1),
        workspace_id="workspace_1",
        actor_id="user_1",
        purpose="为已发布岗位生成图谱",
        mode=SupervisionMode.ASK_ME,
        permissions=(Permission.AGENT_RUN, Permission.KNOWLEDGE_REBUILD),
        enabled_decision_sources=(DecisionSource.HUMAN,),
        maximum_tool_risk=RiskLevel.R2,
    )
