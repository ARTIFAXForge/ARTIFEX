from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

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
from artifex.agent.tools import matching as matching_tools_module
from artifex.agent.tools.matching import (
    CreateMatchToolInput,
    MATCHING_CREATE_TOOL,
    RESUME_SEARCH_TOOL,
    ResumeSearchHandler,
    SearchResumesToolInput,
    matching_create_output,
    matching_create_resource_bindings,
    matching_create_safe_summary,
    validate_matching_action_resources,
)
from artifex.identity.permissions import Permission
from artifex.matching.service import (
    BoundMatchPreparation,
    MatchDetailResult,
    MatchedSkillDetail,
    MissingSkillDetail,
)
from artifex.models.matching import MatchLevel
from artifex.models.resume import ResumeParseStatus
from artifex.storage.postgres.workspace_scope import get_workspace_scope


_DIGEST = "a" * 64
_NOW = datetime(2026, 8, 20, 10, 0, tzinfo=UTC)


def test_resume_search_is_read_only_and_preserves_resume_access_policy() -> None:
    contract = RESUME_SEARCH_TOOL.spec.contract

    assert (contract.name, contract.version) == ("resumes.search", "1")
    assert contract.risk_level is RiskLevel.R1
    assert contract.side_effect_kind is SideEffectKind.NONE
    assert contract.required_permissions == (Permission.DATA_MANAGE,)
    assert contract.allowed_decision_sources == ()
    assert SearchResumesToolInput().status is ResumeParseStatus.SUCCEEDED


def test_resume_search_returns_only_scoped_matching_ready_metadata(monkeypatch) -> None:
    row = SimpleNamespace(
        resume_id="resume_1",
        file_name="算法工程师.pdf",
        parse_status="succeeded",
        parsed_result={"phone": "13800138000"},
    )
    repository = SimpleNamespace(list=AsyncMock(return_value=([row], 1)))

    class Session:
        def __init__(self) -> None:
            self.info = {}
            self.rollback_count = 0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def rollback(self) -> None:
            self.rollback_count += 1

    session = Session()
    monkeypatch.setattr(matching_tools_module, "ResumeRepository", lambda _: repository)
    result = asyncio.run(
        ResumeSearchHandler(lambda: session).invoke(
            SearchResumesToolInput(name_query="算法", limit=3),
            context=_context(),
        )
    )

    assert result.items[0].resume_id == "resume_1"
    assert result.items[0].ready_for_matching is True
    assert result.total == 1
    assert "13800138000" not in result.model_dump_json()
    assert "parsed_result" not in result.model_dump()
    assert get_workspace_scope(session) == "workspace_1"
    assert session.rollback_count == 1
    repository.list.assert_awaited_once_with(
        page=1,
        page_size=3,
        resume_id=None,
        keyword="算法",
        status=ResumeParseStatus.SUCCEEDED,
    )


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
            action_id="agact_match_1",
            action_version=1,
            action_digest=_DIGEST,
            invocation_id="aginv_match_1",
            call_id=call.call_id,
            tool_name=call.tool_name,
            tool_version=call.tool_version,
            input_digest=input_digest,
            risk_level=risk.effective_risk,
            summary={"target_job_id": value.target_job_id},
        )

    async def execute(self, pending, decision, *, context):  # pragma: no cover
        del pending, decision, context
        raise AssertionError("proposal test must not execute the Tool")


def test_matching_create_tool_freezes_exact_reviewed_write_contract() -> None:
    contract = MATCHING_CREATE_TOOL.spec.contract

    assert (MATCHING_CREATE_TOOL.spec.name, MATCHING_CREATE_TOOL.spec.version) == (
        "matching.create_match",
        "1",
    )
    assert contract.risk_level is RiskLevel.R2
    assert contract.impact_class == "matching_result_create"
    assert contract.side_effect_kind is SideEffectKind.LOCAL_TRANSACTION
    assert contract.idempotency is IdempotencyStrategy.INVOCATION_KEY
    assert contract.reconciliation is ReconciliationStrategy.LOOKUP_BY_IDEMPOTENCY_KEY
    assert contract.concurrency is ToolConcurrency.SERIAL
    assert contract.required_permissions == (Permission.ANALYSIS_RUN,)
    assert contract.allowed_modes == (SupervisionMode.ASK_ME,)
    assert contract.allowed_decision_sources == (
        DecisionSource.AI,
        DecisionSource.HUMAN,
    )


def test_matching_review_binds_exact_resources_and_safe_preview_digest() -> None:
    preparation = _preparation()
    summary = matching_create_safe_summary(preparation)
    bindings = matching_create_resource_bindings(preparation, summary)

    resources = validate_matching_action_resources(
        CreateMatchToolInput(target_job_id="job_1", resume_id="resume_1"),
        bindings,
        summary,
    )

    assert resources.job_version_id == "jobv_1"
    assert resources.resume_parse_run_id == "parse_1"
    assert summary["employment_decision"] is False
    assert summary["effect"] == "create_matching_analysis_record"

    tampered = dict(summary)
    tampered["overall_score"] = 0.01
    with pytest.raises(ValueError, match="review view"):
        validate_matching_action_resources(
            CreateMatchToolInput(target_job_id="job_1", resume_id="resume_1"),
            bindings,
            tampered,
        )

    duplicate_bindings = (*bindings, bindings[0].model_copy())
    with pytest.raises(ValueError, match="three exact resource bindings"):
        validate_matching_action_resources(
            CreateMatchToolInput(target_job_id="job_1", resume_id="resume_1"),
            duplicate_bindings,
            summary,
        )


def test_matching_review_and_receipt_bound_skill_lists() -> None:
    preparation = _preparation()
    matched = [
        replace(
            preparation.detail.matched_skills[0],
            skill_id=f"skill_{index}",
            skill_name=f"Skill {index}",
        )
        for index in range(101)
    ]
    missing = [
        replace(
            preparation.detail.missing_skills[0],
            skill_id=f"missing_{index}",
            skill_name=f"Missing {index}",
        )
        for index in range(25)
    ]
    detail = replace(
        preparation.detail,
        matched_skills=matched,
        missing_skills=missing,
    )
    preparation = replace(preparation, detail=detail)

    summary = matching_create_safe_summary(preparation)
    output = matching_create_output(preparation, detail)

    assert summary["missing_skill_count"] == 25
    assert len(summary["missing_skills"]) == 20
    assert output.matched_skill_count == 101
    assert len(output.matched_skills) == 100
    assert output.missing_skill_count == 25
    assert output.skills_truncated is True


def test_matching_create_pipeline_stops_at_formal_human_decision() -> None:
    port = _CapturingActionPort()
    pipeline = ToolCallPipeline(
        ToolRegistry((MATCHING_CREATE_TOOL,)),
        ToolAdmissionService(),
        port,
    )

    observation = asyncio.run(
        pipeline.execute(
            ProposedToolCall(
                call_id="call_match_1",
                tool_name="matching.create_match",
                tool_version="1",
                arguments={
                    "target_job_id": "job_1",
                    "resume_id": "resume_1",
                },
            ),
            context=_context(),
        )
    )

    assert observation.status is ObservationStatus.WAITING_HUMAN
    assert observation.pending_action is not None
    assert len(port.proposals) == 1
    assert isinstance(port.proposals[0][1], CreateMatchToolInput)


@pytest.mark.parametrize(
    ("message", "allowed"),
    [
        ("帮我分析简历 resume_1 与岗位 job_1 的匹配度", True),
        ("请计算这份简历和岗位的能力差距", True),
        ("分析候选人与目标职位的适配度", True),
        ("不要做人岗匹配", False),
        ("请问如何做人岗匹配？", False),
        ("这份简历与岗位匹配吗？", False),
        ("帮我创建一个数据源", False),
    ],
)
def test_matching_create_automatic_decision_requires_explicit_intent(
    message: str,
    allowed: bool,
) -> None:
    decision = AutomaticToolDecisionService().decide(
        MATCHING_CREATE_TOOL,
        user_message=message,
    )

    assert decision.allowed is allowed
    assert (decision.error_code is None) is allowed


def _context() -> ToolExecutionContext:
    return ToolExecutionContext(
        run_id="run_1",
        authorization_snapshot_ref=VersionedRef(id="authz_1", revision=1),
        workspace_id="workspace_1",
        actor_id="user_1",
        purpose="创建一条匹配诊断记录",
        mode=SupervisionMode.ASK_ME,
        permissions=(Permission.AGENT_RUN, Permission.ANALYSIS_RUN),
        enabled_decision_sources=(DecisionSource.HUMAN,),
        maximum_tool_risk=RiskLevel.R2,
    )


def _preparation() -> BoundMatchPreparation:
    detail = MatchDetailResult(
        match_id="match_preview",
        target_job_id="job_1",
        resume_id="resume_1",
        candidate_name=None,
        overall_score=0.72,
        dimension_scores={
            "required_skills": 0.8,
            "preferred_skills": 0.6,
            "project_experience": 0.76,
            "domain_experience": 0.74,
        },
        matched_skills=[
            MatchedSkillDetail(
                skill_id="skill_python",
                skill_name="Python",
                candidate_evidence="使用 Python",
                job_evidence_ids=["evidence_1"],
                score=0.9,
                match_type="exact",
            )
        ],
        missing_skills=[
            MissingSkillDetail(
                skill_id="skill_k8s",
                skill_name="Kubernetes",
                importance=0.8,
                reason="未体现",
            )
        ],
        advantage_skills=[],
        status="succeeded",
        error_message=None,
        match_level=MatchLevel.GOOD,
        created_at=_NOW,
        updated_at=_NOW,
    )
    return BoundMatchPreparation(
        workspace_id="workspace_1",
        target_job_id="job_1",
        job_version_id="jobv_1",
        job_version_number=1,
        job_title="AI 工程师",
        resume_id="resume_1",
        resume_parse_run_id="parse_1",
        resume_run_no=1,
        algorithm_version="e0.1",
        job_snapshot={"job_version_id": "jobv_1", "skills": ["skill_python"]},
        resume_snapshot={"parse_run_id": "parse_1", "skills": ["skill_python"]},
        detail=detail,
    )
