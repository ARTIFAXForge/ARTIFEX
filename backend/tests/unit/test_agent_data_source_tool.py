from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError

from artifex.agent import action_runtime as action_runtime_module
from artifex.agent.tools import data_sources as data_sources_module
from artifex.agent.action_runtime import PostgresToolActionPort
from artifex.agent.contracts import (
    AgentDecisionResume,
    AgentPendingAction,
    DecisionOutcome,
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
    ToolObservation,
    VersionedRef,
)
from artifex.agent.permissions import (
    AutomaticToolDecisionService,
    ToolAdmissionService,
)
from artifex.agent.tools import ToolCallPipeline, ToolRegistry
from artifex.agent.tools.data_sources import (
    CreateDataSourceToolInput,
    DATA_SOURCE_CREATE_TOOL,
    DATA_SOURCE_SEARCH_TOOL,
    DataSourceSearchHandler,
    SearchDataSourcesToolInput,
)
from artifex.agent.tools.execution import invocation_signature
from artifex.identity.permissions import Permission
from artifex.models.agent_action import AgentActionStatus
from artifex.storage.postgres.workspace_scope import get_workspace_scope


_DIGEST = "a" * 64


def test_data_source_search_freezes_read_only_workspace_contract() -> None:
    contract = DATA_SOURCE_SEARCH_TOOL.spec.contract

    assert (contract.name, contract.version) == ("data_sources.search", "1")
    assert contract.risk_level is RiskLevel.R1
    assert contract.side_effect_kind is SideEffectKind.NONE
    assert contract.required_permissions == (Permission.DATA_READ,)
    assert contract.allowed_decision_sources == ()
    assert (
        "模糊关键词"
        in SearchDataSourcesToolInput.model_json_schema()["properties"]["name_query"][
            "description"
        ]
    )


def test_data_source_search_queries_scoped_metadata_without_exposing_urls(
    monkeypatch,
) -> None:
    source = SimpleNamespace(
        source_id="src_1",
        name="校园招聘",
        source_type="job_board",
        trust_level="high",
        status="active",
        base_url="https://private.example/?token=secret",
        description="internal secret",
    )
    repository = SimpleNamespace(list=AsyncMock(return_value=([source], 1)))

    class Session:
        info: dict[str, object]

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
    monkeypatch.setattr(
        data_sources_module, "DataSourceRepository", lambda _: repository
    )
    result = asyncio.run(
        DataSourceSearchHandler(lambda: session).invoke(
            SearchDataSourcesToolInput(name_query="校园", limit=5),
            context=_context(),
        )
    )

    assert result.items[0].source_id == "src_1"
    assert result.total == 1
    assert result.has_more is False
    assert "secret" not in result.model_dump_json()
    assert "base_url" not in result.model_dump()
    assert get_workspace_scope(session) == "workspace_1"
    assert session.rollback_count == 1
    repository.list.assert_awaited_once_with(
        page=1,
        page_size=5,
        source_type=None,
        keyword="校园",
    )


class CapturingActionPort:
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
            summary={"name": value.name},
        )

    async def execute(
        self,
        pending: AgentPendingAction,
        decision: AgentDecisionResume,
        *,
        context: ToolExecutionContext,
    ) -> ToolObservation:
        self.executions.append((pending, decision, context))
        return ToolObservation(
            call_id=pending.call_id,
            tool_name=pending.tool_name,
            tool_version=pending.tool_version,
            status=ObservationStatus.SUCCEEDED,
            output={"source_id": "src_1"},
            input_digest=pending.input_digest,
        )


def test_data_source_create_tool_freezes_exact_write_contract() -> None:
    contract = DATA_SOURCE_CREATE_TOOL.spec.contract

    assert (
        DATA_SOURCE_CREATE_TOOL.spec.name,
        DATA_SOURCE_CREATE_TOOL.spec.version,
    ) == (
        "data_sources.create",
        "1",
    )
    assert contract.risk_level is RiskLevel.R2
    assert contract.impact_class == "data_source_create"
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
    assert len(DATA_SOURCE_CREATE_TOOL.spec.digest) == 64


@pytest.mark.parametrize(
    "base_url",
    [
        "https://user:password@jobs.example.com",
        "https://jobs.example.com?token=secret",
        "https://jobs.example.com#private",
    ],
)
def test_data_source_create_tool_rejects_credentials_in_reviewed_url(
    base_url: str,
) -> None:
    with pytest.raises(ValidationError):
        CreateDataSourceToolInput(
            name="示例招聘站",
            source_type="job_board",
            base_url=base_url,
            trust_level="high",
        )


def test_data_source_create_pipeline_persists_action_before_handler_execution() -> None:
    port = CapturingActionPort()
    registry = ToolRegistry((DATA_SOURCE_CREATE_TOOL,))
    pipeline = ToolCallPipeline(registry, ToolAdmissionService(), port)

    observation = asyncio.run(
        pipeline.execute(
            ProposedToolCall(
                call_id="call_create_source_1",
                tool_name="data_sources.create",
                tool_version="1",
                arguments={
                    "name": "示例招聘站",
                    "source_type": "job_board",
                    "base_url": "https://jobs.example.com",
                    "license": "authorized",
                    "trust_level": "high",
                    "description": "经授权的职位数据源",
                },
            ),
            context=_context(),
        )
    )

    assert observation.status is ObservationStatus.WAITING_HUMAN
    assert observation.error_code == "HUMAN_DECISION_REQUIRED"
    assert observation.pending_action is not None
    assert observation.pending_action.action_id == "agact_1"
    assert len(port.proposals) == 1
    proposed_value = port.proposals[0][1]
    proposed_call = port.proposals[0][2]
    assert isinstance(proposed_value, CreateDataSourceToolInput)
    assert proposed_call.arguments["base_url"] == "https://jobs.example.com/"
    assert observation.input_digest == invocation_signature(proposed_call)
    assert not port.executions


def test_data_source_create_pipeline_resumes_only_the_bound_decision() -> None:
    port = CapturingActionPort()
    registry = ToolRegistry((DATA_SOURCE_CREATE_TOOL,))
    pipeline = ToolCallPipeline(registry, ToolAdmissionService(), port)
    pending = AgentPendingAction(
        action_id="agact_1",
        action_version=1,
        action_digest=_DIGEST,
        invocation_id="aginv_1",
        call_id="call_create_source_1",
        tool_name="data_sources.create",
        tool_version="1",
        input_digest="b" * 64,
        risk_level=RiskLevel.R2,
        summary={"name": "示例招聘站"},
    )
    decision = AgentDecisionResume(
        decision_id="agdec_1",
        action_id=pending.action_id,
        action_version=pending.action_version,
        action_digest=pending.action_digest,
        outcome=DecisionOutcome.APPROVE,
    )

    result = asyncio.run(pipeline.resume_action(pending, decision, context=_context()))

    assert result.status is ObservationStatus.SUCCEEDED
    assert result.output == {"source_id": "src_1"}
    assert port.executions == [(pending, decision, _context())]


@pytest.mark.parametrize(
    ("message", "allowed"),
    [
        ("帮我创建一个数据源", True),
        ("请在当前工作区新建数据源", True),
        ("Create a data source for this workspace", True),
        ("不要帮我创建数据源", False),
        ("请问如何创建数据源？", False),
        ("帮我创建一份岗位报告，再列出现有数据源", False),
        ("随便发点什么", False),
    ],
)
def test_data_source_create_automatic_decision_requires_explicit_intent(
    message: str,
    allowed: bool,
) -> None:
    decision = AutomaticToolDecisionService().decide(
        DATA_SOURCE_CREATE_TOOL,
        user_message=message,
    )

    assert decision.allowed is allowed
    assert (decision.error_code is None) is allowed


def test_denied_action_materializes_observation_before_rollback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    protected_fields = {
        "call_id",
        "tool_name",
        "tool_version",
        "input_digest",
    }

    class ExpiringInvocation:
        expired = False
        invocation_id = "aginv_1"
        call_id = "call_create_source_1"
        tool_name = "data_sources.create"
        tool_version = "1"
        input_digest = "b" * 64

        def __getattribute__(self, name: str):
            if name in protected_fields and object.__getattribute__(self, "expired"):
                raise RuntimeError("expired ORM attribute was accessed")
            return object.__getattribute__(self, name)

    invocation = ExpiringInvocation()
    action = SimpleNamespace(
        action_id="agact_1",
        invocation_id=invocation.invocation_id,
        status=AgentActionStatus.DENIED.value,
    )
    decision = SimpleNamespace(decision_id="agdec_1")
    repository = SimpleNamespace(
        get_action=AsyncMock(return_value=action),
        get_invocation=AsyncMock(return_value=invocation),
        get_current_decision=AsyncMock(return_value=decision),
        get_receipt=AsyncMock(return_value=None),
    )

    class ExpiringSession:
        def __init__(self) -> None:
            self.info: dict[str, object] = {}
            self.rollback_count = 0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def rollback(self) -> None:
            self.rollback_count += 1
            invocation.expired = True

    session = ExpiringSession()
    claim = SimpleNamespace(workspace_id="workspace_1", run_id="run_1")
    port = PostgresToolActionPort(lambda: session, claim, SimpleNamespace())
    monkeypatch.setattr(
        action_runtime_module,
        "AgentActionRepository",
        lambda _: repository,
    )
    monkeypatch.setattr(
        action_runtime_module,
        "validate_persisted_tool_action",
        Mock(return_value=(object(), SimpleNamespace(required_permissions=()))),
    )
    monkeypatch.setattr(
        action_runtime_module,
        "_validated_decision_contract",
        lambda *_: SimpleNamespace(outcome=DecisionOutcome.DENY),
    )
    monkeypatch.setattr(
        port,
        "_lock_attempt",
        AsyncMock(return_value=SimpleNamespace(run=object())),
    )
    monkeypatch.setattr(
        port,
        "_lock_live_authorization",
        AsyncMock(return_value=SimpleNamespace(permissions=())),
    )
    monkeypatch.setattr(port, "_validate_execution_binding", Mock())
    pending = SimpleNamespace(action_id="agact_1")

    observation = asyncio.run(port.execute(pending, object(), context=_context()))

    assert observation.status is ObservationStatus.DENIED
    assert observation.error_code == "ACTION_DENIED"
    assert observation.call_id == "call_create_source_1"
    assert session.rollback_count == 1


def _context() -> ToolExecutionContext:
    return ToolExecutionContext(
        run_id="run_1",
        authorization_snapshot_ref=VersionedRef(id="authz_1", revision=1),
        workspace_id="workspace_1",
        actor_id="user_1",
        purpose="创建经批准的数据源",
        mode=SupervisionMode.ASK_ME,
        permissions=(Permission.AGENT_RUN, Permission.DATA_MANAGE),
        enabled_decision_sources=(DecisionSource.HUMAN,),
        maximum_tool_risk=RiskLevel.R2,
    )
