from __future__ import annotations

import asyncio

from artifex.agent.contracts import RiskLevel
from artifex.agent.execution import SafeToolExecutor
from artifex.agent.security import (
    AgentCapability,
    ApprovalBinding,
    AsyncSqlAlchemyAuditSink,
    AuditEvent,
    InMemoryApprovalStore,
    InMemoryAuditSink,
    SafetyDecision,
    SafetyGateway,
    ToolActionRequest,
    default_manifests,
)
from artifex.agent.security.post_condition import DefaultPostConditionValidator, PostConditionFailure


def _capability(*tools: str, risk: RiskLevel = RiskLevel.R3) -> AgentCapability:
    return AgentCapability(
        allowed_tools=frozenset(tools),
        readable_resources=frozenset({"jobs", "web", "emerging_jobs", "knowledge"}),
        writable_resources=frozenset({"matches", "job_postings", "data_sources", "job_graphs"}),
        allowed_workspace_ids=frozenset({"ws_a"}),
        max_risk_level=risk,
    )


def _action(tool: str, arguments: dict[str, object], *, workspace: str = "ws_a") -> ToolActionRequest:
    return ToolActionRequest(
        action_id=f"action-{tool.replace('.', '-')}",
        run_id="run-1",
        session_id="session-1",
        workspace_id=workspace,
        tool_name=tool,
        arguments=arguments,
        target_resource="jobs",
    )


def test_granted_read_is_allowed_and_audited() -> None:
    audit = InMemoryAuditSink()
    gateway = SafetyGateway(manifests=default_manifests(), audit=audit)
    result = asyncio.run(gateway.evaluate_action(_action("jobs.search", {"keyword": "后端工程师"}), _capability("jobs.search", risk=RiskLevel.R0)))
    assert result.decision is SafetyDecision.ALLOW
    assert audit.events[0].policy_decision == "allow"


def test_ungranted_tool_is_denied_even_when_manifest_exists() -> None:
    gateway = SafetyGateway(manifests=default_manifests())
    result = asyncio.run(gateway.evaluate_action(_action("job_postings.import", {"records": []}), _capability("jobs.search")))
    assert (result.decision, result.reason_code) == (SafetyDecision.DENY, "AGENT_TOOL_NOT_GRANTED")


def test_web_search_blocks_email_and_allows_public_query() -> None:
    gateway = SafetyGateway(manifests=default_manifests())
    capability = _capability("web.search", risk=RiskLevel.R1)
    blocked = asyncio.run(gateway.evaluate_action(_action("web.search", {"query": "candidate a@example.com"}), capability))
    assert blocked.reason_code == "AGENT_DATA_EGRESS_DENIED"
    allowed = asyncio.run(gateway.evaluate_action(_action("web.search", {"query": "AI Agent Engineer RAG skills"}), capability))
    assert allowed.decision is SafetyDecision.ALLOW


def test_r3_requires_exact_approval_and_changed_arguments_invalidate_it() -> None:
    approvals = InMemoryApprovalStore()
    gateway = SafetyGateway(manifests=default_manifests(), approvals=approvals)
    capability = _capability("job_postings.import")
    action = _action("job_postings.import", {"records": ["a"]}).model_copy(update={"preview_hash": "preview-1"})
    pending = asyncio.run(gateway.evaluate_action(action, capability))
    assert pending.decision is SafetyDecision.ASK_USER
    binding = ApprovalBinding.for_action(approval_id="approval-1", tool_name=action.tool_name, arguments=action.arguments, target_resource=action.target_resource, risk_level=RiskLevel.R3, scope="ws_a", preview_hash="preview-1")
    approvals.add(binding)
    approved = asyncio.run(gateway.evaluate_action(action, capability, approval=binding))
    assert approved.decision is SafetyDecision.ALLOW
    changed = asyncio.run(gateway.evaluate_action(_action("job_postings.import", {"records": ["a", "b"]}).model_copy(update={"preview_hash": "preview-1"}), capability, approval=binding))
    assert changed.decision is SafetyDecision.ASK_USER


def test_repeat_and_workspace_scope_are_fail_closed() -> None:
    gateway = SafetyGateway(manifests=default_manifests())
    capability = _capability("jobs.search", risk=RiskLevel.R0)
    action = _action("jobs.search", {"keyword": "后端工程师", "limit": 5})
    assert asyncio.run(gateway.evaluate_action(action, capability)).decision is SafetyDecision.ALLOW
    repeated = asyncio.run(gateway.evaluate_action(action.model_copy(update={"action_id": "new-call-id"}), capability))
    assert repeated.reason_code == "AGENT_REPEATED_ACTION"
    cross_workspace = asyncio.run(gateway.evaluate_action(_action("jobs.search", {"keyword": "x"}, workspace="ws_b"), capability))
    assert cross_workspace.reason_code == "AGENT_WORKSPACE_SCOPE_DENIED"


def test_safe_executor_never_calls_handler_before_allow() -> None:
    called = False

    async def handler(_: dict[str, object]) -> str:
        nonlocal called
        called = True
        return "executed"

    gateway = SafetyGateway(manifests=default_manifests())
    executor = SafeToolExecutor(gateway, {"jobs.search": handler})
    denied = asyncio.run(executor.execute(_action("jobs.search", {}), _capability("other.tool")))
    assert denied.reason_code == "AGENT_TOOL_NOT_GRANTED"
    assert called is False


def test_action_fingerprint_includes_workspace() -> None:
    from artifex.agent.security import action_fingerprint

    assert action_fingerprint("jobs.search", {"limit": 5}, workspace_id="ws_a") != action_fingerprint("jobs.search", {"limit": 5}, workspace_id="ws_b")


def test_post_condition_rejects_cross_workspace_and_excessive_writes() -> None:
    validator = DefaultPostConditionValidator()
    action = _action("job_postings.import", {"records": ["a"]})
    try:
        asyncio.run(validator.validate(action, {"workspace_id": "ws_b"}))
    except PostConditionFailure as error:
        assert error.code == "AGENT_SECURITY_POST_CONDITION_FAILED"
    else:
        raise AssertionError("out-of-scope result was accepted")
    try:
        asyncio.run(validator.validate(action, {"written_count": 2}))
    except PostConditionFailure:
        pass
    else:
        raise AssertionError("excessive write result was accepted")


def test_async_sqlalchemy_audit_sink_persists_without_schema_changes() -> None:
    class Session:
        def __init__(self) -> None:
            self.records = []
            self.committed = False

        def add(self, record: object) -> None:
            self.records.append(record)

        async def commit(self) -> None:
            self.committed = True

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

    session = Session()

    def factory() -> Session:
        return session

    sink = AsyncSqlAlchemyAuditSink(factory)
    sink.record(
        AuditEvent(
            action_id="action-1",
            run_id="run-1",
            workspace_id="ws_a",
            tool_name="jobs.search",
            action_fingerprint="a" * 64,
            risk_level=RiskLevel.R0,
            capability_check="ALLOW",
            resource_scope_check="ALLOW",
            network_check="ALLOW",
            data_egress_check="ALLOW",
            repeat_check="ALLOW",
            budget_check="ALLOW",
            policy_decision="allow",
            approval_required=False,
            operation_type="read",
        )
    )
    asyncio.run(sink.flush())
    assert session.committed is True
    assert session.records[0].action == "agent.security.decision"
    assert session.records[0].workspace_id == "ws_a"
