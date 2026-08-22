from __future__ import annotations

import asyncio
from datetime import UTC, datetime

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
from artifex.agent.tools.job_postings import (
    ImportJobPostingsToolInput,
    JOB_POSTINGS_IMPORT_TOOL,
    JobPostingImportItemInput,
    job_postings_import_resource_bindings,
    job_postings_import_safe_summary,
    resolved_external_id,
    validate_job_postings_import_action_resources,
)
from artifex.identity.permissions import Permission


_NOW = datetime(2026, 8, 20, 12, 0, tzinfo=UTC)
_DIGEST = "a" * 64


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
            action_id="agact_import_1",
            action_version=1,
            action_digest=_DIGEST,
            invocation_id="aginv_import_1",
            call_id=call.call_id,
            tool_name=call.tool_name,
            tool_version=call.tool_version,
            input_digest=input_digest,
            risk_level=risk.effective_risk,
            summary={"source_id": value.source_id},
        )

    async def execute(self, pending, decision, *, context):  # pragma: no cover
        del pending, decision, context
        raise AssertionError("proposal test must not execute the Tool")


def test_job_postings_import_tool_freezes_reviewed_r2_contract() -> None:
    contract = JOB_POSTINGS_IMPORT_TOOL.spec.contract

    assert (
        JOB_POSTINGS_IMPORT_TOOL.spec.name,
        JOB_POSTINGS_IMPORT_TOOL.spec.version,
    ) == ("job_postings.import", "1")
    assert contract.risk_level is RiskLevel.R2
    assert contract.side_effect_kind is SideEffectKind.LOCAL_TRANSACTION
    assert contract.idempotency is IdempotencyStrategy.INVOCATION_KEY
    assert contract.reconciliation is ReconciliationStrategy.LOOKUP_BY_IDEMPOTENCY_KEY
    assert contract.concurrency is ToolConcurrency.SERIAL
    assert contract.required_permissions == (Permission.DATA_MANAGE,)
    assert contract.allowed_modes == (SupervisionMode.ASK_ME,)
    assert contract.allowed_decision_sources == (
        DecisionSource.AI,
        DecisionSource.HUMAN,
    )


def test_job_postings_import_review_binds_hashes_without_raw_jd() -> None:
    value = _input()
    summary = job_postings_import_safe_summary(
        value,
        source_id="src_1",
        source_name="招聘站",
        source_type="job_board",
        trust_level="high",
        source_status="active",
        source_updated_at=_NOW,
    )
    bindings = job_postings_import_resource_bindings(summary)
    resources = validate_job_postings_import_action_resources(
        value,
        bindings,
        summary,
    )

    assert resources.source_id == "src_1"
    assert summary["submitted_count"] == 1
    assert "负责 Python 平台" not in str(summary)
    item = summary["items"][0]
    assert item["external_id"].startswith("agent_jd_")
    assert len(item["content_sha256"]) == 64
    assert item["company"] == "示例公司"

    tampered = dict(summary)
    tampered["total_character_count"] = 1
    with pytest.raises(ValueError, match="canonical input"):
        validate_job_postings_import_action_resources(value, bindings, tampered)


def test_job_postings_import_derives_stable_external_id() -> None:
    item = JobPostingImportItemInput(raw_jd="负责 Python 平台")
    assert resolved_external_id(item) == resolved_external_id(item)
    assert resolved_external_id(item).startswith("agent_jd_")
    assert (
        resolved_external_id(
            JobPostingImportItemInput(
                external_id="source-job-7",
                raw_jd="负责 Python 平台",
            )
        )
        == "source-job-7"
    )


def test_job_postings_import_pipeline_stops_at_human_decision() -> None:
    port = _CapturingActionPort()
    pipeline = ToolCallPipeline(
        ToolRegistry((JOB_POSTINGS_IMPORT_TOOL,)),
        ToolAdmissionService(),
        port,
    )

    observation = asyncio.run(
        pipeline.execute(
            ProposedToolCall(
                call_id="call_import_1",
                tool_name="job_postings.import",
                tool_version="1",
                arguments=_input().model_dump(mode="json"),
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
        ("帮我把这份 JD 导入到数据源", True),
        ("导入下面的职位描述", True),
        ("please import this job posting", True),
        ("不要导入这份 JD", False),
        ("如何导入 JD？", False),
        ("查询这份 JD", False),
    ],
)
def test_job_postings_import_requires_explicit_user_intent(
    message: str,
    allowed: bool,
) -> None:
    decision = AutomaticToolDecisionService().decide(
        JOB_POSTINGS_IMPORT_TOOL,
        user_message=message,
    )
    assert decision.allowed is allowed


def _input() -> ImportJobPostingsToolInput:
    return ImportJobPostingsToolInput(
        source_id="src_1",
        items=(
            JobPostingImportItemInput(
                raw_jd="负责 Python 平台",
                company="示例公司",
                url="https://jobs.example.com/1",
                published_at=_NOW,
            ),
        ),
    )


def _context() -> ToolExecutionContext:
    return ToolExecutionContext(
        run_id="run_1",
        authorization_snapshot_ref=VersionedRef(id="authz_1", revision=1),
        workspace_id="workspace_1",
        actor_id="user_1",
        purpose="导入用户提供的 JD",
        mode=SupervisionMode.ASK_ME,
        permissions=(Permission.AGENT_RUN, Permission.DATA_MANAGE),
        enabled_decision_sources=(DecisionSource.HUMAN,),
        maximum_tool_risk=RiskLevel.R2,
    )
