from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.agent import action_runtime as action_runtime_module
from artifex.agent.action_runtime import PostgresToolActionPort
from artifex.agent.contracts import (
    AgentDecisionResume,
    AgentPendingAction,
    DecisionSource,
    IdempotencyStrategy,
    ObservationStatus,
    ProposedToolCall,
    ReconciliationStrategy,
    ResourceBinding,
    RiskLevel,
    SideEffectKind,
    SupervisionMode,
    ToolConcurrency,
    ToolExecutionContext,
    VersionedRef,
)
from artifex.agent.permissions import (
    AutomaticToolDecisionService,
    ToolAdmissionService,
)
from artifex.agent.security import (
    AgentCapability,
    SafetyDecision,
    SafetyGateway,
    ToolActionRequest,
    default_manifests,
)
from artifex.agent.tools import ToolCallPipeline, ToolRegistry
from artifex.agent.tools.emerging_jobs import (
    EMERGING_ANALYZE_TOOL,
    EMERGING_CANDIDATES_TOOL,
    EmergingAnalyzeActionResources,
    EmergingAnalyzeToolInput,
    EmergingAnalyzeToolOutput,
    EmergingCandidatesToolInput,
    EmergingCandidatesToolOutput,
    emerging_analyze_output,
    emerging_analyze_resource_bindings,
    emerging_analyze_safe_summary,
    emerging_listed_snapshot_digest,
    validate_emerging_analyze_action_resources,
)
from artifex.agent.tools.spec import DeclaredRiskClassifier, RegisteredTool
from artifex.discovery.pipeline import run_discovery
from artifex.discovery.schema import (
    CandidateSkill,
    DiscoveryAnalysisResult,
    EmergingRoleCandidateResult,
    JobListing,
    ListingSkill,
    MemberEvidence,
)
from artifex.discovery.service_types import DiscoveryRunRecord
from artifex.identity.permissions import Permission
from artifex.models.agent_action import AgentActionStatus
from artifex.storage.postgres.discovery import EmergingRoleDiscoveryRepository


_DIGEST = "a" * 64


class _CapturingActionPort:
    def __init__(self) -> None:
        self.proposals = []
        self.executions = []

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
            action_id="agact_1",
            action_version=1,
            action_digest=_DIGEST,
            invocation_id="aginv_1",
            call_id=call.call_id,
            tool_name=call.tool_name,
            tool_version=call.tool_version,
            input_digest=input_digest,
            risk_level=risk.effective_risk,
            summary={"effect": "create_emerging_role_analysis_run"},
        )

    async def execute(
        self,
        pending: AgentPendingAction,
        decision: AgentDecisionResume,
        *,
        context: ToolExecutionContext,
    ) -> object:
        self.executions.append((pending, decision, context))
        return SimpleNamespace(
            status=ObservationStatus.SUCCEEDED,
            call_id=pending.call_id,
            tool_name=pending.tool_name,
            tool_version=pending.tool_version,
            input_digest=pending.input_digest,
            output={
                "discovery_run_id": "run_1",
                "analysis_version": "emerging-role-discovery/1.4",
                "novelty_threshold": 0.5,
                "min_cluster_members": 1,
                "listed_count": 3,
                "novel_count": 2,
                "cluster_count": 1,
                "candidate_count": 1,
                "status": "succeeded",
                "effect": "create_emerging_role_analysis_run",
            },
        )


class _CandidatesHandler:
    async def invoke(self, value, *, context):
        assert value.candidate_id is None
        assert context.workspace_id == "workspace_1"
        return EmergingCandidatesToolOutput(
            items=(),
            detail=None,
            page=value.page,
            page_size=value.page_size,
            total=0,
            has_next=False,
        )


def test_emerging_analyze_tool_freezes_exact_write_contract() -> None:
    contract = EMERGING_ANALYZE_TOOL.spec.contract

    assert (EMERGING_ANALYZE_TOOL.spec.name, EMERGING_ANALYZE_TOOL.spec.version) == (
        "emerging_jobs.analyze",
        "1",
    )
    assert contract.risk_level is RiskLevel.R2
    assert contract.impact_class == "emerging_role_analysis_run"
    assert contract.side_effect_kind is SideEffectKind.LOCAL_TRANSACTION
    assert contract.idempotency is IdempotencyStrategy.INVOCATION_KEY
    assert contract.reconciliation is ReconciliationStrategy.LOOKUP_BY_IDEMPOTENCY_KEY
    assert contract.concurrency is ToolConcurrency.SERIAL
    assert contract.required_permissions == (Permission.CATALOG_EDIT,)
    assert contract.allowed_modes == (SupervisionMode.ASK_ME,)
    assert contract.allowed_decision_sources == (
        DecisionSource.AI,
        DecisionSource.HUMAN,
    )
    assert len(EMERGING_ANALYZE_TOOL.spec.digest) == 64


def test_emerging_analysis_security_manifest_requires_scope_and_approval() -> None:
    manifests = default_manifests()
    manifest = manifests["emerging_jobs.analyze"]
    gateway = SafetyGateway(manifests=manifests)
    action = ToolActionRequest(
        action_id="action-emerging",
        run_id="run-1",
        workspace_id="workspace_1",
        tool_name="emerging_jobs.analyze",
        arguments={"novelty_threshold": 0.65},
    )
    capability = AgentCapability(
        allowed_tools=frozenset({"emerging_jobs.analyze"}),
        readable_resources=frozenset({"jobs", "knowledge"}),
        writable_resources=frozenset(),
        allowed_workspace_ids=frozenset({"workspace_1"}),
        max_risk_level=RiskLevel.R2,
    )

    assert manifest.default_risk is RiskLevel.R2
    assert manifest.persistent_side_effect is True
    assert manifest.write_resources == frozenset({"emerging_jobs"})
    assert manifest.approval_required is True

    missing_scope = asyncio.run(gateway.evaluate_action(action, capability))
    assert missing_scope.reason_code == "AGENT_RESOURCE_SCOPE_DENIED"

    granted = capability.model_copy(
        update={"writable_resources": frozenset({"emerging_jobs"})}
    )
    pending = asyncio.run(gateway.evaluate_action(action, granted))
    assert pending.decision is SafetyDecision.ASK_USER
    assert pending.reason_code == "AGENT_APPROVAL_REQUIRED"


def test_emerging_analyze_input_is_bounded() -> None:
    assert EmergingAnalyzeToolInput().novelty_threshold is None
    assert EmergingAnalyzeToolInput(novelty_threshold=0.6).novelty_threshold == 0.6
    assert EmergingAnalyzeToolInput(min_cluster_members=2).min_cluster_members == 2
    with pytest.raises(ValidationError):
        EmergingAnalyzeToolInput(novelty_threshold=1.1)
    with pytest.raises(ValidationError):
        EmergingAnalyzeToolInput(novelty_threshold=-0.1)
    with pytest.raises(ValidationError):
        EmergingAnalyzeToolInput(min_cluster_members=0)


def test_emerging_analyze_pipeline_waits_for_human_decision() -> None:
    port = _CapturingActionPort()
    registry = ToolRegistry((EMERGING_ANALYZE_TOOL,))
    pipeline = ToolCallPipeline(registry, ToolAdmissionService(), port)

    observation = asyncio.run(
        pipeline.execute(
            ProposedToolCall(
                call_id="call_analyze_1",
                tool_name="emerging_jobs.analyze",
                tool_version="1",
                arguments={"novelty_threshold": 0.5},
            ),
            context=_analyze_context(),
        )
    )

    assert observation.status is ObservationStatus.WAITING_HUMAN
    assert observation.error_code == "HUMAN_DECISION_REQUIRED"
    assert observation.pending_action is not None
    assert len(port.proposals) == 1
    proposed_value = port.proposals[0][1]
    assert isinstance(proposed_value, EmergingAnalyzeToolInput)
    assert not port.executions


def test_emerging_analyze_approval_only_handler_is_a_tripwire() -> None:
    with pytest.raises(
        RuntimeError,
        match="must execute through the approved Action port",
    ):
        asyncio.run(
            EMERGING_ANALYZE_TOOL.handler.invoke(
                EmergingAnalyzeToolInput(),
                context=_analyze_context(),
            )
        )


@pytest.mark.parametrize(
    ("message", "allowed"),
    [
        ("帮我发现当前工作区里的新兴岗位", True),
        ("请扫描当前工作区里的新兴职位", True),
        ("Please discover any emerging roles in this workspace", True),
        ("请挖掘潜在的新兴角色", True),
        ("不要帮我分析新兴角色", False),
        ("请问什么是新兴岗位？", False),
        ("帮我写一份普通岗位报告", False),
        ("随便发点什么", False),
    ],
)
def test_emerging_analyze_automatic_decision_requires_explicit_intent(
    message: str,
    allowed: bool,
) -> None:
    decision = AutomaticToolDecisionService().decide(
        EMERGING_ANALYZE_TOOL,
        user_message=message,
    )
    assert decision.allowed is allowed
    assert (decision.error_code is None) is allowed


def test_emerging_candidates_tool_freezes_read_only_contract() -> None:
    contract = EMERGING_CANDIDATES_TOOL.spec.contract

    assert (
        EMERGING_CANDIDATES_TOOL.spec.name,
        EMERGING_CANDIDATES_TOOL.spec.version,
    ) == (
        "emerging_jobs.candidates",
        "1",
    )
    assert contract.risk_level is RiskLevel.R1
    assert contract.side_effect_kind is SideEffectKind.NONE
    assert contract.idempotency is IdempotencyStrategy.NONE
    assert contract.reconciliation is ReconciliationStrategy.NONE
    assert contract.concurrency is ToolConcurrency.PARALLEL_READ
    assert contract.required_permissions == (Permission.CATALOG_READ,)
    assert contract.allowed_decision_sources == ()


def test_emerging_candidates_input_is_bounded() -> None:
    assert EmergingCandidatesToolInput().page == 1
    assert EmergingCandidatesToolInput(page_size=20).page_size == 20
    assert EmergingCandidatesToolInput(name_query="AI Agent").name_query == "AI Agent"
    with pytest.raises(ValidationError):
        EmergingCandidatesToolInput(page=0)
    with pytest.raises(ValidationError):
        EmergingCandidatesToolInput(page_size=101)
    with pytest.raises(ValidationError):
        EmergingCandidatesToolInput(name_query=" ")
    with pytest.raises(ValidationError):
        EmergingCandidatesToolInput(name_query="x" * 101)


def test_emerging_candidates_repository_fuzzy_search_is_bounded_and_escapes_input() -> (
    None
):
    scalar_result = MagicMock()
    scalar_result.all.return_value = []
    session = MagicMock(spec=AsyncSession)
    session.scalar = AsyncMock(return_value=0)
    session.scalars = AsyncMock(return_value=scalar_result)

    items, total = asyncio.run(
        EmergingRoleDiscoveryRepository(session).list_candidates(
            page=2,
            page_size=5,
            name_query="AI% Agent",
        )
    )

    assert items == ()
    assert total == 0
    count = session.scalar.await_args.args[0]
    page = session.scalars.await_args.args[0]
    count_sql = str(count.compile(dialect=postgresql.dialect())).casefold()
    page_compiled = page.compile(dialect=postgresql.dialect())
    page_sql = str(page_compiled).casefold()
    assert "emerging_role_candidates.name ilike" in count_sql
    assert "emerging_role_candidates.field_hint ilike" in count_sql
    assert "emerging_role_candidates.summary ilike" in count_sql
    assert "order by case" in page_sql
    assert "%AI\\%%" in {str(value) for value in page_compiled.params.values()}
    assert page._offset_clause.value == 5
    assert page._limit_clause.value == 5


def test_emerging_candidates_executes_without_decision() -> None:
    tool = RegisteredTool(
        spec=EMERGING_CANDIDATES_TOOL.spec,
        handler=_CandidatesHandler(),
        risk_classifier=DeclaredRiskClassifier(),
    )
    pipeline = ToolCallPipeline(
        ToolRegistry((tool,)),
        ToolAdmissionService(),
    )
    observation = asyncio.run(
        pipeline.execute(
            ProposedToolCall(
                call_id="call_candidates_1",
                tool_name="emerging_jobs.candidates",
                tool_version="1",
                arguments={"page": 1, "page_size": 10},
            ),
            context=_read_context(),
        )
    )

    assert observation.status is ObservationStatus.SUCCEEDED
    assert observation.output["items"] == []
    assert observation.output["total"] == 0


def test_emerging_analyze_binds_exact_listed_input_snapshot() -> None:
    listings = _listings()
    result = run_discovery(listings)
    bindings = emerging_analyze_resource_bindings(result, listings)

    assert len(bindings) == 1
    binding = bindings[0]
    assert binding.resource_type == "emerging_input_snapshot"
    assert binding.resource_id == "current_listed"
    assert binding.version == result.analysis_version
    assert binding.precondition == "exact_listed_input_at_proposal"
    assert binding.content_hash == emerging_listed_snapshot_digest(listings)

    resources = validate_emerging_analyze_action_resources(
        emerging_analyze_safe_summary(result),
        bindings,
    )
    assert resources.analysis_version == result.analysis_version
    assert resources.listed_content_hash == binding.content_hash
    assert resources.novelty_threshold == result.novelty_threshold
    assert resources.min_cluster_members == result.min_cluster_members
    assert resources.listed_count == result.listed_count
    assert resources.novel_count == result.novel_count
    assert resources.cluster_count == result.cluster_count
    assert resources.candidate_count == result.candidate_count
    with pytest.raises(ValueError):
        validate_emerging_analyze_action_resources(
            emerging_analyze_safe_summary(result),
            (),
        )


def test_emerging_analyze_safe_summary_is_bounded_and_deterministic() -> None:
    result = _fabricated_result()
    summary = emerging_analyze_safe_summary(result)

    assert summary["candidate_count"] == 1
    assert summary["analysis_version"] == "emerging-role-discovery/1.4"
    preview = summary["candidates"][0]
    assert preview["name"] == "新兴 AI 岗位"
    assert preview["summary"] == ("S" * 600)
    assert emerging_analyze_safe_summary(result) == summary

    record = DiscoveryRunRecord(
        discovery_run_id="run_x",
        workspace_id="workspace_1",
        analysis_version="emerging-role-discovery/1.4",
        novelty_threshold=0.5,
        min_cluster_members=1,
        listed_count=3,
        novel_count=2,
        cluster_count=1,
        candidate_count=1,
        candidates=(),
    )
    output = emerging_analyze_output(record)
    assert isinstance(output, EmergingAnalyzeToolOutput)
    assert output.discovery_run_id == "run_x"
    assert output.effect == "create_emerging_role_analysis_run"
    assert output.status == "succeeded"


def test_emerging_analyze_resource_binding_rejects_shape_tampering() -> None:
    listings = _listings()
    result = run_discovery(listings)
    bindings = emerging_analyze_resource_bindings(result, listings)
    tampered = tuple(
        ResourceBinding(
            resource_type=binding.resource_type,
            resource_id="other_snapshot",
            version=binding.version,
            content_hash=binding.content_hash,
            precondition=binding.precondition,
        )
        for binding in bindings
    )
    with pytest.raises(ValueError):
        validate_emerging_analyze_action_resources(
            emerging_analyze_safe_summary(result),
            tampered,
        )


def test_execute_emerging_analyze_fails_closed_when_input_changed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """批准后已发布岗位输入变化 -> 不落库并返回 EMERGING_INPUT_CHANGED。"""
    port = _build_execution_port(monkeypatch)
    repository = SimpleNamespace(
        list_listings=AsyncMock(return_value=()),
        add_run=AsyncMock(),
        flush=AsyncMock(),
    )
    monkeypatch.setattr(
        action_runtime_module,
        "EmergingRoleDiscoveryRepository",
        lambda _session: repository,
    )
    monkeypatch.setattr(
        action_runtime_module,
        "emerging_listed_snapshot_digest",
        lambda _listings: "snapshot_at_proposal",
    )
    resources = _resources(listed_content_hash="snapshot_at_execution")
    _set_analyze_validate(monkeypatch, resources)

    observation = asyncio.run(
        port._execute_emerging_analyze(
            _FakeSession(),
            pending=object(),
            decision_resume=object(),
            locked=_locked(),
            repository=object(),
            invocation=_invocation(),
            action=_action(),
            decision=SimpleNamespace(),
            context=_analyze_context(),
            live=SimpleNamespace(permissions=()),
        )
    )

    assert observation.error_code == "EMERGING_INPUT_CHANGED"
    port._fail_execution.assert_awaited_once()
    repository.add_run.assert_not_awaited()
    assert port._fail_execution.await_args.kwargs["error_code"] == (
        "EMERGING_INPUT_CHANGED"
    )


def test_execute_emerging_analyze_fails_closed_when_result_diverges(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """重跑结果与审批预览计数不一致 -> 不落库并 fail-closed。"""
    port = _build_execution_port(monkeypatch)
    repository = SimpleNamespace(
        list_listings=AsyncMock(return_value=()),
        add_run=AsyncMock(),
        flush=AsyncMock(),
    )
    monkeypatch.setattr(
        action_runtime_module,
        "EmergingRoleDiscoveryRepository",
        lambda _session: repository,
    )
    monkeypatch.setattr(
        action_runtime_module,
        "emerging_listed_snapshot_digest",
        lambda _listings: _DIGEST,
    )
    monkeypatch.setattr(
        action_runtime_module,
        "run_discovery",
        lambda _listings, **kwargs: SimpleNamespace(
            analysis_version="emerging-role-discovery/1.4",
            listed_count=3,
            novel_count=2,
            cluster_count=1,
            candidate_count=5,
        ),
    )
    monkeypatch.setattr(
        action_runtime_module,
        "build_run_record",
        lambda _workspace, _result: object(),
    )
    _set_analyze_validate(monkeypatch, _resources(candidate_count=1))

    observation = asyncio.run(
        port._execute_emerging_analyze(
            _FakeSession(),
            pending=object(),
            decision_resume=object(),
            locked=_locked(),
            repository=object(),
            invocation=_invocation(),
            action=_action(),
            decision=SimpleNamespace(),
            context=_analyze_context(),
            live=SimpleNamespace(permissions=()),
        )
    )

    assert observation.error_code == "EMERGING_INPUT_CHANGED"
    assert port._fail_execution.await_args.kwargs["error_code"] == (
        "EMERGING_INPUT_CHANGED"
    )
    repository.add_run.assert_not_awaited()


def test_execute_emerging_analyze_persists_and_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """输入与重跑结果一致时落库，并通过审批动作端口返回安全投影输出。"""
    port = _build_execution_port(monkeypatch)
    repository = SimpleNamespace(
        list_listings=AsyncMock(return_value=()),
        add_run=AsyncMock(),
        flush=AsyncMock(),
    )
    monkeypatch.setattr(
        action_runtime_module,
        "EmergingRoleDiscoveryRepository",
        lambda _session: repository,
    )
    monkeypatch.setattr(
        action_runtime_module,
        "emerging_listed_snapshot_digest",
        lambda _listings: _DIGEST,
    )
    monkeypatch.setattr(
        action_runtime_module,
        "run_discovery",
        lambda _listings, **kwargs: SimpleNamespace(
            analysis_version="emerging-role-discovery/1.4",
            listed_count=3,
            novel_count=2,
            cluster_count=1,
            candidate_count=1,
        ),
    )
    record = DiscoveryRunRecord(
        discovery_run_id="run_zz",
        workspace_id="workspace_1",
        analysis_version="emerging-role-discovery/1.4",
        novelty_threshold=0.5,
        min_cluster_members=1,
        listed_count=3,
        novel_count=2,
        cluster_count=1,
        candidate_count=1,
        candidates=(),
    )
    record_builder = lambda _workspace, _result: record  # noqa: E731
    monkeypatch.setattr(action_runtime_module, "build_run_record", record_builder)
    monkeypatch.setattr(
        action_runtime_module,
        "emerging_analyze_output",
        lambda _record: EmergingAnalyzeToolOutput(
            discovery_run_id="run_zz",
            analysis_version="emerging-role-discovery/1.4",
            novelty_threshold=0.5,
            min_cluster_members=1,
            listed_count=3,
            novel_count=2,
            cluster_count=1,
            candidate_count=1,
        ),
    )
    _set_analyze_validate(monkeypatch, _resources())

    observation = asyncio.run(
        port._execute_emerging_analyze(
            _FakeSession(),
            pending=object(),
            decision_resume=object(),
            locked=_locked(),
            repository=object(),
            invocation=_invocation(),
            action=_action(),
            decision=SimpleNamespace(),
            context=_analyze_context(),
            live=SimpleNamespace(permissions=()),
        )
    )

    assert observation.error_code is None
    port._fail_execution.assert_not_awaited()
    port._succeed_execution.assert_awaited_once()
    repository.add_run.assert_awaited_once_with(record)
    repository.flush.assert_awaited_once()
    assert port._succeed_execution.await_args.kwargs["output"]["discovery_run_id"] == (
        "run_zz"
    )


def _build_execution_port(monkeypatch: pytest.MonkeyPatch) -> PostgresToolActionPort:
    port = PostgresToolActionPort(
        lambda: object(),
        SimpleNamespace(workspace_id="workspace_1", run_id="run_1"),
        SimpleNamespace(),
    )
    port._fail_execution = AsyncMock(
        return_value=SimpleNamespace(
            status=ObservationStatus.FAILED,
            error_code="EMERGING_INPUT_CHANGED",
        )
    )
    port._succeed_execution = AsyncMock(
        return_value=SimpleNamespace(
            status=ObservationStatus.SUCCEEDED,
            error_code=None,
        )
    )
    port._relock_approved_execution = AsyncMock(
        return_value=SimpleNamespace(
            locked=_locked(),
            live=SimpleNamespace(permissions=()),
            repository=object(),
            invocation=_invocation(),
            action=_action(),
            decision=SimpleNamespace(),
            replay=None,
            error_code=None,
        )
    )
    return port


def _set_analyze_validate(
    monkeypatch: pytest.MonkeyPatch,
    resources: EmergingAnalyzeActionResources,
) -> None:
    def _validate(_invocation, _action):
        return (
            EmergingAnalyzeToolInput(novelty_threshold=0.5),
            object(),
            resources,
        )

    monkeypatch.setattr(
        action_runtime_module,
        "validate_emerging_analyze_action",
        _validate,
    )


def _resources(**overrides) -> EmergingAnalyzeActionResources:
    base = dict(
        analysis_version="emerging-role-discovery/1.4",
        listed_content_hash=_DIGEST,
        novelty_threshold=0.5,
        min_cluster_members=1,
        listed_count=3,
        novel_count=2,
        cluster_count=1,
        candidate_count=1,
    )
    base.update(overrides)
    return EmergingAnalyzeActionResources(**base)


def _locked():
    return SimpleNamespace(
        run=SimpleNamespace(workspace_id="workspace_1"),
        now=SimpleNamespace(),
    )


def _invocation():
    return SimpleNamespace(
        tool_name="emerging_jobs.analyze",
        tool_version="1",
        tool_spec_digest=EMERGING_ANALYZE_TOOL.spec.digest,
        call_id="call_1",
        input_digest="b" * 64,
    )


def _action():
    return SimpleNamespace(
        action_id="agact_1",
        invocation_id="aginv_1",
        status=AgentActionStatus.APPROVED.value,
        row_version=1,
        updated_at=None,
    )


class _FakeSession:
    def __init__(self) -> None:
        self._nested = _Nested()
        self.rollback = AsyncMock()

    def begin_nested(self):
        return self._nested


class _Nested:
    async def __aenter__(self) -> _Nested:
        return self

    async def __aexit__(self, *_args) -> None:
        return None


def _listings() -> tuple[JobListing, ...]:
    return (
        JobListing(
            job_id="job_1",
            job_version_id="jobv_1",
            name="RAG 工程师",
            field="artificial_intelligence",
            skills=(
                ListingSkill(skill_id="s_python", name="Python"),
                ListingSkill(skill_id="s_rag", name="RAG"),
            ),
        ),
        JobListing(
            job_id="job_2",
            job_version_id="jobv_2",
            name="RAG 工程师",
            field="artificial_intelligence",
            skills=(ListingSkill(skill_id="s_rag", name="RAG"),),
        ),
        JobListing(
            job_id="job_3",
            job_version_id="jobv_3",
            name="Java 工程师",
            field="software",
            skills=(ListingSkill(skill_id="s_java", name="Java"),),
        ),
    )


def _fabricated_result() -> DiscoveryAnalysisResult:
    return DiscoveryAnalysisResult(
        analysis_version="emerging-role-discovery/1.4",
        novelty_threshold=0.5,
        min_cluster_members=1,
        listed_count=3,
        novel_count=2,
        cluster_count=1,
        candidates=(
            EmergingRoleCandidateResult(
                name="新兴 AI 岗位",
                field_hint="artificial_intelligence",
                summary="S" * 600,
                novelty=0.9,
                coherence=0.8,
                members=(
                    MemberEvidence(
                        job_id="job_1",
                        job_version_id="jobv_1",
                        name="RAG 工程师",
                        field="artificial_intelligence",
                        novelty=0.9,
                        weight=1.0,
                        sort_order=1,
                    ),
                ),
                skills=(
                    CandidateSkill(
                        skill_id="s_rag",
                        name="RAG",
                        requirement_type="required",
                        weight=1.0,
                        member_count=2,
                    ),
                ),
            ),
        ),
    )


def _analyze_context() -> ToolExecutionContext:
    return ToolExecutionContext(
        run_id="run_1",
        authorization_snapshot_ref=VersionedRef(id="authz_1", revision=1),
        workspace_id="workspace_1",
        actor_id="user_1",
        purpose="触发新兴岗位发现分析",
        mode=SupervisionMode.ASK_ME,
        permissions=(Permission.AGENT_RUN, Permission.CATALOG_EDIT),
        enabled_decision_sources=(DecisionSource.HUMAN,),
        maximum_tool_risk=RiskLevel.R2,
    )


def _read_context() -> ToolExecutionContext:
    return ToolExecutionContext(
        run_id="run_1",
        authorization_snapshot_ref=VersionedRef(id="authz_1", revision=1),
        workspace_id="workspace_1",
        actor_id="user_1",
        purpose="查询新兴岗位候选",
        mode=SupervisionMode.ASK_ME,
        permissions=(Permission.AGENT_RUN, Permission.CATALOG_READ),
        enabled_decision_sources=(DecisionSource.HUMAN,),
        maximum_tool_risk=RiskLevel.R2,
    )
