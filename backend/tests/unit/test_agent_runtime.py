from __future__ import annotations

import asyncio
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest

from artifex.agent import runtime as runtime_module
from artifex.agent.contracts import (
    AgentBudget,
    AgentInputQuestion,
    AgentInputRequest,
    ApprovalPolicy,
    BudgetState,
    RiskLevel,
    SupervisionMode,
    TerminalReason,
)
from artifex.agent.errors import ToolNotFoundError
from artifex.agent.permissions import ToolAdmissionService
from artifex.agent.progress import PostgresAgentProgressSink
from artifex.agent.events import (
    agent_message_content_hash,
    agent_run_request_digest,
)
from artifex.agent.query import AgentQueryGraph
from artifex.agent.runtime import (
    F1B_RUNTIME_CAPABILITIES,
    F1B_TOOL_REGISTRY,
    AgentRuntimeActorRejectedError,
    AgentRuntimeContextError,
    DurableAgentGraphRunner,
    PostgresCurrentAgentAuthorizationPort,
)
from artifex.agent.tools import ToolCallPipeline
from artifex.agent.tools.data_sources import DataSourceSearchHandler
from artifex.agent.tools.jobs import HybridJobSearchHandler
from artifex.agent.tools.matching import ResumeSearchHandler
from artifex.agent.worker import (
    AgentRunCancellationRequestedError,
    AttemptOutcomeStatus,
)
from artifex.core.reasoning import ReasoningEffort
from artifex.core.settings import Settings
from artifex.identity.permissions import Permission
from artifex.models.agent import (
    AgentMessage,
    AgentMessageRole,
    AgentMessageType,
    AgentRun,
    AgentRunStatus,
    AgentSupervisionStatus,
)
from artifex.models.identity import User, Workspace, WorkspaceMembership
from artifex.storage.postgres import AsyncSessionFactory
from artifex.storage.postgres.agent import CheckpointHead, RunLeaseClaim


NOW = datetime(2026, 8, 13, 8, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("tool_name", "expected_digest"),
    [
        (
            "data_sources.create",
            "27e21b886db26d069f395a2f6d67cbc8b354af36863affe6468625f1067a2f76",
        ),
        (
            "emerging_jobs.analyze",
            "19b662416a450f328dbe24bd86740d16b3c184c029ed4b42821034a7054adf8c",
        ),
        (
            "graphs.generate_job",
            "96caf8b12070eaa337cfc5d710695cd66b00d1318285b470451684cbd8c7cca5",
        ),
        (
            "job_postings.import",
            "4f0a3a35808fcf8cb15fa0715d9c008f7640d92c69d56794700f288035d27d83",
        ),
        (
            "matching.create_match",
            "c450ac21f11b5c87abb6ce54cdd0dd5a5f9893e4c57f30875ca9ee7e79ae5ce6",
        ),
    ],
)
def test_planner_catalog_explains_write_tools_without_invalidating_approved_actions(
    tool_name: str,
    expected_digest: str,
) -> None:
    tool = F1B_TOOL_REGISTRY.resolve(tool_name, "1")
    catalog = F1B_TOOL_REGISTRY.visible_tools(
        mode=SupervisionMode.ASK_ME,
        permissions=tuple(Permission),
        maximum_risk=RiskLevel.R2,
    )
    entry = next(item for item in catalog if item.name == tool_name)

    assert tool.spec.digest == expected_digest
    assert entry.description != tool.spec.contract.description
    assert all(
        property_schema.get("description")
        for property_schema in entry.input_schema["properties"].values()
    )
    assert all(
        not property_schema.get("description")
        for property_schema in tool.spec.input_model.model_json_schema()[
            "properties"
        ].values()
    )
    if tool_name == "job_postings.import":
        nested = entry.input_schema["$defs"]["JobPostingImportItemInput"]
        assert "原始岗位描述" in nested["properties"]["raw_jd"]["description"]


def test_read_discovery_tools_remain_scoped_to_existing_business_permissions() -> None:
    catalog = F1B_TOOL_REGISTRY.visible_tools(
        mode=SupervisionMode.ASK_ME,
        permissions=(Permission.AGENT_RUN, Permission.DATA_READ),
        maximum_risk=RiskLevel.R2,
    )
    names = {tool.name for tool in catalog}

    assert "data_sources.search" in names
    assert "resumes.search" not in names
    assert "data_sources.create" not in names


class _ExecuteResult:
    def __init__(self, row: object | None) -> None:
        self._row = row

    def one_or_none(self) -> tuple[object, ...] | None:
        return cast(tuple[object, ...] | None, self._row)

    def scalar_one_or_none(self) -> object | None:
        if isinstance(self._row, tuple):
            assert len(self._row) == 1
            return self._row[0]
        return self._row

    def all(self) -> list[object]:
        if self._row is None:
            return []
        if isinstance(self._row, list):
            return list(self._row)
        return [self._row]


class _FakeSession:
    def __init__(self, row: object | None) -> None:
        self.info: dict[str, object] = {}
        self.row = row
        self.statement: object | None = None
        self.execute_called = False
        self.rollback_count = 0
        self.exited = False

    async def __aenter__(self) -> _FakeSession:
        return self

    async def __aexit__(
        self,
        _exc_type: object,
        _exc: object,
        _traceback: object,
    ) -> None:
        self.exited = True

    async def execute(self, statement: object) -> _ExecuteResult:
        self.statement = statement
        self.execute_called = True
        return _ExecuteResult(self.row)

    async def scalars(self, statement: object) -> _ExecuteResult:
        self.statement = statement
        return _ExecuteResult([] if self.execute_called else self.row)

    async def scalar(self, statement: object) -> object | None:
        self.statement = statement
        return None

    async def rollback(self) -> None:
        self.rollback_count += 1


class _FakeSessionFactory:
    def __init__(self, rows: list[object | None]) -> None:
        self._rows = iter(rows)
        self.sessions: list[_FakeSession] = []

    def __call__(self) -> _FakeSession:
        session = _FakeSession(next(self._rows))
        self.sessions.append(session)
        return session


class _NeverPlanner:
    def __init__(self) -> None:
        self.calls = 0

    async def plan(self, _request: object, **_kwargs: object) -> object:
        self.calls += 1
        raise AssertionError("revoked authorization must not reach the planner")


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "environment": "production",
        "auth_mode": "required",
        "auth_dev_workspace_id": "ws-1",
        "agent_websearch_enabled": True,
        "agent_websearch_provider": "offline",
        "agent_websearch_timeout_seconds": 8.0,
        "agent_websearch_duckduckgo_base_url": "https://html.duckduckgo.com/",
    }
    values.update(overrides)
    return cast(Settings, SimpleNamespace(**values))


def _run(
    *,
    actor_type: str = "user",
    actor_id: str = "user-1",
    requested_reasoning_effort: ReasoningEffort | None = None,
    effective_reasoning_effort: ReasoningEffort | None = None,
    requested_model: str | None = None,
    requested_approval_policy: ApprovalPolicy | None = None,
) -> AgentRun:
    budget = AgentBudget()
    request_payload: dict[str, object] = {
        "workspace_id": "ws-1",
        "actor_type": actor_type,
        "actor_id": actor_id,
        "session_id": "session-1",
        "workflow_name": "general",
        "workflow_version": "1.0",
        "purpose": "answer the user",
        "mode": SupervisionMode.ASK_ME,
        "user_message": "hello",
        "budget": budget,
    }
    if requested_reasoning_effort is not None:
        request_payload["reasoning_effort"] = requested_reasoning_effort
    if requested_model is not None:
        request_payload["model"] = requested_model
    if requested_approval_policy is not None:
        request_payload["approval_policy"] = requested_approval_policy
    return AgentRun(
        run_id="run-1",
        workspace_id="ws-1",
        session_id="session-1",
        created_by_actor_type=actor_type,
        created_by_actor_id=actor_id,
        contract_version="artifex-agent/1.0",
        workflow_name="general",
        workflow_version="1.0",
        purpose="answer the user",
        requested_mode=SupervisionMode.ASK_ME.value,
        effective_mode=SupervisionMode.ASK_ME.value,
        requested_reasoning_effort=(
            requested_reasoning_effort.value
            if requested_reasoning_effort is not None
            else None
        ),
        effective_reasoning_effort=(
            effective_reasoning_effort.value
            if effective_reasoning_effort is not None
            else None
        ),
        status=AgentRunStatus.RUNNING.value,
        request_digest=agent_run_request_digest(request_payload),
        budget_schema_version="artifex-agent-budget/1.0",
        budget_limits=budget.model_dump(mode="json"),
        created_at=NOW,
        updated_at=NOW + timedelta(seconds=1),
    )


def _message(
    *,
    actor_type: str = "user",
    actor_id: str = "user-1",
    requested_model: str | None = None,
    effective_model: str | None = None,
    requested_approval_policy: ApprovalPolicy | None = None,
    approval_policy: ApprovalPolicy | None = None,
) -> AgentMessage:
    content: dict[str, object] = {"text": "hello"}
    if requested_model is not None:
        content["requested_model"] = requested_model
    if effective_model is not None:
        content["effective_model"] = effective_model
    if requested_approval_policy is not None:
        content["requested_approval_policy"] = requested_approval_policy.value
    if approval_policy is not None:
        content["approval_policy"] = approval_policy.value
    return AgentMessage(
        message_id="message-1",
        workspace_id="ws-1",
        session_id="session-1",
        run_id="run-1",
        sequence=1,
        role=AgentMessageRole.USER.value,
        message_type=AgentMessageType.USER_MESSAGE.value,
        content_schema_version="artifex-agent-message/1.0",
        content=content,
        content_hash=agent_message_content_hash(
            schema_version="artifex-agent-message/1.0",
            content=content,
        ),
        actor_type=actor_type,
        actor_id=actor_id,
        created_at=NOW,
    )


def _input_response(
    *,
    pending_input_id: str = "input-1",
    pending_input_version: int = 1,
    checkpoint_version: int = 7,
) -> AgentMessage:
    content = {
        "pending_input_id": pending_input_id,
        "pending_input_version": pending_input_version,
        "checkpoint_version": checkpoint_version,
        "answers": {"experience": "Five years"},
    }
    return AgentMessage(
        message_id="message-response-1",
        workspace_id="ws-1",
        session_id="session-1",
        run_id="run-1",
        sequence=3,
        role=AgentMessageRole.USER.value,
        message_type=AgentMessageType.INPUT_RESPONSE.value,
        content_schema_version="artifex-agent-message/1.0",
        content=content,
        content_hash=agent_message_content_hash(
            schema_version="artifex-agent-message/1.0",
            content=content,
        ),
        actor_type="user",
        actor_id="user-1",
        pending_input_id=pending_input_id,
        idempotency_key="answer-1",
        created_at=NOW,
    )


def _pending_input() -> AgentInputRequest:
    return AgentInputRequest(
        pending_input_id="input-1",
        pending_input_version=1,
        questions=(
            AgentInputQuestion(
                question_id="experience",
                prompt="Years of experience?",
            ),
        ),
    )


def _input_request(
    *,
    checkpoint_version: int = 7,
) -> AgentMessage:
    content = {
        **_pending_input().model_dump(mode="json"),
        "checkpoint_version": checkpoint_version,
    }
    return AgentMessage(
        message_id="message-request-1",
        workspace_id="ws-1",
        session_id="session-1",
        run_id="run-1",
        sequence=2,
        role=AgentMessageRole.ASSISTANT.value,
        message_type=AgentMessageType.INPUT_REQUEST.value,
        content_schema_version="artifex-agent-message/1.0",
        content=content,
        content_hash=agent_message_content_hash(
            schema_version="artifex-agent-message/1.0",
            content=content,
        ),
        actor_type=None,
        actor_id=None,
        pending_input_id="input-1",
        idempotency_key="request-1",
        created_at=NOW,
    )


def _user(*, status: str = "active") -> User:
    return User(
        user_id="user-1",
        email="user@example.com",
        email_normalized="user@example.com",
        display_name="User",
        status=status,
        updated_at=NOW + timedelta(seconds=2),
    )


def _workspace() -> Workspace:
    return Workspace(
        workspace_id="ws-1",
        organization_id="org-1",
        name="Workspace",
        slug="workspace",
        reviewer_can_run_agent=False,
        deleted_at=None,
        updated_at=NOW + timedelta(seconds=3),
    )


def _membership(*, role: str = "owner") -> WorkspaceMembership:
    return WorkspaceMembership(
        workspace_id="ws-1",
        user_id="user-1",
        role=role,
        updated_at=NOW + timedelta(seconds=4),
    )


def _claim(
    *,
    attempt_count: int = 1,
    checkpoint_head: CheckpointHead | None = None,
) -> RunLeaseClaim:
    return RunLeaseClaim(
        run_id="run-1",
        workspace_id="ws-1",
        session_id="session-1",
        supervision_session_id="supervision-1",
        worker_id="worker-1",
        attempt_count=attempt_count,
        claimed_at=NOW + timedelta(seconds=attempt_count),
        locked_until=NOW + timedelta(minutes=1),
        reclaimed=checkpoint_head is not None,
        recovery_count=max(0, attempt_count - 1),
        budget_state=BudgetState().model_dump(mode="json"),
        status=AgentRunStatus.RUNNING,
        checkpoint_head=checkpoint_head,
        supervision_status=AgentSupervisionStatus.ACTIVE,
    )


def _row(
    *,
    run: AgentRun | None = None,
    message: AgentMessage | None = None,
    user: User | None = None,
    workspace: Workspace | None = None,
    membership: WorkspaceMembership | None = None,
) -> tuple[object, ...]:
    return (
        run or _run(),
        message or _message(),
        _user() if user is None else user,
        _workspace() if workspace is None else workspace,
        _membership() if membership is None else membership,
    )


def _completed_state() -> dict[str, object]:
    return {
        "graph_version": "agent-query-graph/1.0.0",
        "request": {},
        "authorization": {},
        "budget_state": BudgetState(
            turns=1,
            llm_requests=1,
            input_tokens=7,
            output_tokens=3,
        ).model_dump(mode="json"),
        "observations": [],
        "pending_calls": [],
        "final_response": "done",
        "pending_call_id": None,
        "terminal_reason": TerminalReason.COMPLETED.value,
        "error_code": None,
        "planner_model": "fake",
        "planner_prompt_version": "1",
    }


def _install_execution_fakes(
    monkeypatch: pytest.MonkeyPatch,
    *,
    factory: _FakeSessionFactory,
    states: Iterator[dict[str, object]],
    captures: dict[str, Any],
    cancel: bool = False,
) -> None:
    class _Adapter:
        def __init__(
            self,
            delegate: object,
            port: object,
            fence: object,
            *,
            expected_head_version: int | None,
        ) -> None:
            index = len(captures.setdefault("adapters", []))
            pending_inputs = cast(
                list[Mapping[str, object] | None],
                captures.get("checkpoint_pending_inputs", []),
            )
            self._pending_input = (
                pending_inputs[index] if index < len(pending_inputs) else None
            )
            self.published_head_version = (
                1 if expected_head_version is None else expected_head_version + 1
            )
            captures.setdefault("adapters", []).append(
                (delegate, port, fence, expected_head_version)
            )

        async def bootstrap_attempt(self, source: object) -> dict[str, object]:
            assert factory.sessions[-1].exited is True
            captures.setdefault("sources", []).append(source)
            return {
                "configurable": {
                    "thread_id": "run-1",
                    "checkpoint_ns": "",
                    "checkpoint_id": "seed-exact",
                }
            }

        async def aget_tuple(self, _config: object) -> object:
            channel_values: dict[str, object] = {}
            if self._pending_input is not None:
                channel_values["pending_input"] = dict(self._pending_input)
                channel_values["budget_state"] = BudgetState(
                    turns=1,
                    llm_requests=1,
                ).model_dump(mode="json")
            return SimpleNamespace(checkpoint={"channel_values": channel_values})

    class _Graph:
        def __init__(
            self,
            planner: object,
            registry: object,
            pipeline: object,
            capabilities: object,
            *,
            checkpointer: object,
            authorization_port: object,
            progress_sink: object,
        ) -> None:
            captures.setdefault("graphs", []).append(
                (
                    planner,
                    registry,
                    pipeline,
                    capabilities,
                    checkpointer,
                    authorization_port,
                    progress_sink,
                )
            )

        async def ainvoke_durable(
            self,
            request: object,
            authorization: object,
            *,
            checkpoint_config: object,
            resume: bool,
            resume_input: Mapping[str, object] | None = None,
            context_history: tuple[object, ...] = (),
        ) -> dict[str, object]:
            captures.setdefault("calls", []).append(
                (
                    request,
                    authorization,
                    checkpoint_config,
                    resume,
                    resume_input,
                    context_history,
                )
            )
            if cancel:
                raise asyncio.CancelledError
            return next(states)

    monkeypatch.setattr(runtime_module, "FencedCheckpointAdapter", _Adapter)
    monkeypatch.setattr(runtime_module, "AgentQueryGraph", _Graph)


def test_runner_closes_context_transaction_and_starts_exact_tool_graph(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _FakeSessionFactory([_row()])
    captures: dict[str, Any] = {}
    _install_execution_fakes(
        monkeypatch,
        factory=factory,
        states=iter([_completed_state()]),
        captures=captures,
    )
    planner = object()
    runner = DurableAgentGraphRunner(
        cast(AsyncSessionFactory, factory),
        lambda: cast(Any, object()),
        cast(Any, planner),
        _settings(),
    )

    outcome = asyncio.run(runner.run_attempt(_claim()))

    assert outcome.status is AttemptOutcomeStatus.COMPLETED
    assert outcome.error is None
    assert outcome.state["final_response"] == "done"
    assert outcome.final_response == "done"
    assert outcome.checkpoint_head_version == 1
    assert outcome.budget == _completed_state()["budget_state"]
    assert factory.sessions[0].rollback_count == 1
    assert factory.sessions[0].exited is True
    graph_planner, registry, _, capabilities, _, authorization_port, progress_sink = (
        captures["graphs"][0]
    )
    assert graph_planner is planner
    assert registry is not F1B_TOOL_REGISTRY
    assert len(registry) == 25
    assert registry.resolve("data_sources.create", "1") is not None
    assert isinstance(
        registry.resolve("data_sources.search", "1").handler,
        DataSourceSearchHandler,
    )
    assert registry.resolve("job_postings.import", "1") is not None
    assert registry.resolve("graphs.generate_job", "1") is not None
    assert registry.resolve("emerging_jobs.analyze", "1") is not None
    assert registry.resolve("web.search", "1") is not None
    assert registry.resolve("emerging_jobs.candidates", "1") is not None
    assert registry.resolve("skills.search", "1") is not None
    assert registry.resolve("fields.search", "1") is not None
    assert registry.resolve("imports.status", "1") is not None
    assert registry.resolve("source_discovery.runs", "1") is not None
    assert registry.resolve("evaluations.get", "1") is not None
    assert registry.resolve("matching.search", "1") is not None
    assert registry.resolve("recommendations.get", "1") is not None
    assert registry.resolve("learning_paths.get", "1") is not None
    assert registry.resolve("resumes.profile", "1") is not None
    assert registry.resolve("jobs.quality", "1") is not None
    assert registry.resolve("jobs.status", "1") is not None
    assert registry.resolve("jobs.evolution.get", "1") is not None
    assert registry.resolve("ecosystem.trends", "1") is not None
    assert registry.resolve("graphs.get_job", "1") is not None
    assert registry.resolve("graphs.get_field", "1") is not None
    assert isinstance(
        registry.resolve("jobs.search", "1").handler,
        HybridJobSearchHandler,
    )
    with pytest.raises(ToolNotFoundError):
        registry.resolve("jobs.get", "1")
    assert registry.resolve("matching.create_match", "1") is not None
    assert isinstance(
        registry.resolve("resumes.search", "1").handler,
        ResumeSearchHandler,
    )
    assert capabilities == F1B_RUNTIME_CAPABILITIES
    assert isinstance(authorization_port, PostgresCurrentAgentAuthorizationPort)
    assert isinstance(progress_sink, PostgresAgentProgressSink)
    (
        request,
        authorization,
        checkpoint_config,
        resume,
        resume_input,
        context_history,
    ) = captures["calls"][0]
    assert request.user_message == "hello"
    assert Permission.AGENT_RUN in authorization.permissions
    assert authorization.snapshot_ref.revision > 0
    assert authorization.workspace_authz_epoch > 0
    assert checkpoint_config["configurable"]["checkpoint_id"] == "seed-exact"
    assert resume is False
    assert resume_input is None
    assert context_history == ()


def test_recovery_uses_exact_head_and_fresh_current_permissions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner_row = _row()
    reviewer_row = (
        _run(),
        _message(),
        _user(),
        _workspace(),
        _membership(role="reviewer"),
    )
    factory = _FakeSessionFactory([owner_row, reviewer_row])
    captures: dict[str, Any] = {}
    _install_execution_fakes(
        monkeypatch,
        factory=factory,
        states=iter([_completed_state(), _completed_state()]),
        captures=captures,
    )
    runner = DurableAgentGraphRunner(
        cast(AsyncSessionFactory, factory),
        lambda: cast(Any, object()),
        cast(Any, object()),
        _settings(),
    )

    async def exercise() -> None:
        await runner.run_attempt(_claim())
        await runner.run_attempt(
            _claim(
                attempt_count=2,
                checkpoint_head=CheckpointHead(
                    namespace="run:run-1:attempt:1",
                    checkpoint_id="checkpoint-1",
                    attempt_count=1,
                    version=7,
                ),
            )
        )

    asyncio.run(exercise())

    first_authorization = captures["calls"][0][1]
    resumed_authorization = captures["calls"][1][1]
    assert Permission.AGENT_RUN in first_authorization.permissions
    assert Permission.AGENT_RUN not in resumed_authorization.permissions
    assert captures["calls"][1][3] is True
    assert captures["calls"][1][4] is None
    assert captures["adapters"][1][3] == 7
    source = captures["sources"][1]
    assert source.namespace == "run:run-1:attempt:1"
    assert source.checkpoint_id == "checkpoint-1"
    assert source.version == 7


def test_recovery_resumes_only_with_response_bound_to_checkpoint_pending_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pending_input = {
        "pending_input_id": "input-1",
        "pending_input_version": 1,
        "questions": [{"question_id": "experience", "prompt": "Years of experience?"}],
    }
    factory = _FakeSessionFactory([_row(), [_input_request(), _input_response()]])
    captures: dict[str, Any] = {
        "checkpoint_pending_inputs": [pending_input],
    }
    _install_execution_fakes(
        monkeypatch,
        factory=factory,
        states=iter([_completed_state()]),
        captures=captures,
    )
    runner = DurableAgentGraphRunner(
        cast(AsyncSessionFactory, factory),
        lambda: cast(Any, object()),
        cast(Any, object()),
        _settings(),
    )

    outcome = asyncio.run(
        runner.run_attempt(
            _claim(
                attempt_count=2,
                checkpoint_head=CheckpointHead(
                    namespace="run:run-1:attempt:1",
                    checkpoint_id="checkpoint-1",
                    attempt_count=1,
                    version=7,
                ),
            )
        )
    )

    assert outcome.status is AttemptOutcomeStatus.COMPLETED
    assert captures["calls"][0][3] is True
    assert captures["calls"][0][4] == {
        "pending_input_id": "input-1",
        "pending_input_version": 1,
        "answers": {"experience": "Five years"},
    }
    assert len(factory.sessions) == 2
    assert factory.sessions[1].rollback_count == 1
    assert factory.sessions[1].exited is True


def test_recovery_before_wait_settlement_rematerializes_pending_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _FakeSessionFactory([_row(), []])
    captures: dict[str, Any] = {
        "checkpoint_pending_inputs": [_pending_input().model_dump(mode="json")],
    }
    _install_execution_fakes(
        monkeypatch,
        factory=factory,
        states=iter([]),
        captures=captures,
    )
    runner = DurableAgentGraphRunner(
        cast(AsyncSessionFactory, factory),
        lambda: cast(Any, object()),
        cast(Any, object()),
        _settings(),
    )

    outcome = asyncio.run(
        runner.run_attempt(
            _claim(
                attempt_count=2,
                checkpoint_head=CheckpointHead(
                    namespace="run:run-1:attempt:1",
                    checkpoint_id="checkpoint-1",
                    attempt_count=1,
                    version=7,
                ),
            )
        )
    )

    assert outcome.status is AttemptOutcomeStatus.WAITING
    assert outcome.pending_input == _pending_input().model_dump(mode="json")
    assert outcome.checkpoint_head_version == 8
    assert outcome.budget["llm_requests"] == 1
    assert captures.get("calls", []) == []
    assert factory.sessions[1].rollback_count == 1


def test_runnable_run_with_materialized_request_but_no_response_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _FakeSessionFactory([_row(), [_input_request()]])
    captures: dict[str, Any] = {
        "checkpoint_pending_inputs": [_pending_input().model_dump(mode="json")],
    }
    _install_execution_fakes(
        monkeypatch,
        factory=factory,
        states=iter([]),
        captures=captures,
    )
    runner = DurableAgentGraphRunner(
        cast(AsyncSessionFactory, factory),
        lambda: cast(Any, object()),
        cast(Any, object()),
        _settings(),
    )

    with pytest.raises(AgentRuntimeContextError, match="has no response"):
        asyncio.run(
            runner.run_attempt(
                _claim(
                    attempt_count=2,
                    checkpoint_head=CheckpointHead(
                        namespace="run:run-1:attempt:1",
                        checkpoint_id="checkpoint-1",
                        attempt_count=1,
                        version=7,
                    ),
                )
            )
        )

    assert captures.get("calls", []) == []


def test_persisted_response_projection_resumes_real_langgraph_interrupt() -> None:
    from langgraph.checkpoint.memory import InMemorySaver

    from artifex.agent.contracts import (
        AgentInputQuestion,
        PlannerTurn,
        PlannerTurnKind,
        ProposedInputRequest,
    )
    from artifex.agent.planner import PlannedTurn
    from artifex.llm import LLMUsage

    class _InputThenFinalPlanner:
        def __init__(self) -> None:
            self.calls = 0

        async def plan(self, _request: object, **_kwargs: object) -> PlannedTurn:
            self.calls += 1
            if self.calls == 1:
                turn = PlannerTurn(
                    kind=PlannerTurnKind.INPUT_REQUEST,
                    input_request=ProposedInputRequest(
                        questions=(
                            AgentInputQuestion(
                                question_id="experience",
                                prompt="Years of experience?",
                            ),
                        )
                    ),
                )
            else:
                turn = PlannerTurn(
                    kind=PlannerTurnKind.FINAL,
                    final_response="done after answer",
                )
            return PlannedTurn(
                turn=turn,
                usage=LLMUsage(requests=1),
                model_name="fake",
            )

    async def exercise() -> None:
        saver = InMemorySaver()
        planner = _InputThenFinalPlanner()
        graph = AgentQueryGraph(
            cast(Any, planner),
            F1B_TOOL_REGISTRY,
            ToolCallPipeline(F1B_TOOL_REGISTRY, ToolAdmissionService()),
            F1B_RUNTIME_CAPABILITIES,
            checkpointer=saver,
        )
        request = runtime_module._run_request(_run(), _message(), _claim())
        authorization = runtime_module._authorization_snapshot(
            run=_run(),
            message=_message(),
            user=_user(),
            workspace=_workspace(),
            membership=_membership(),
            claim=_claim(),
            settings=_settings(),
        )
        config = {
            "configurable": {
                "thread_id": "run-1",
                "checkpoint_ns": "",
            }
        }
        interrupted = await graph.ainvoke_durable(
            request,
            authorization,
            checkpoint_config=config,
        )
        pending = cast(dict[str, object], interrupted["pending_input"])
        saved = await saver.aget_tuple(config)
        assert saved is not None

        response = runtime_module._input_response_content(
            _input_response(
                pending_input_id=cast(str, pending["pending_input_id"]),
                pending_input_version=cast(
                    int,
                    pending["pending_input_version"],
                ),
            ),
            pending_input=AgentInputRequest.model_validate(pending),
            maximum_checkpoint_version=7,
        )
        assert "checkpoint_version" not in response

        completed = await graph.ainvoke_durable(
            request,
            authorization,
            checkpoint_config=saved.config,
            resume=True,
            resume_input=response,
        )

        assert completed["terminal_reason"] == TerminalReason.COMPLETED.value
        assert completed["final_response"] == "done after answer"
        assert planner.calls == 2

    asyncio.run(exercise())


def test_persisted_input_response_hash_mismatch_is_rejected() -> None:
    message = _input_response()
    message.content = {
        **message.content,
        "answers": {"experience": "tampered"},
    }

    with pytest.raises(AgentRuntimeContextError, match="content hash"):
        runtime_module._input_response_content(
            message,
            pending_input=_pending_input(),
            maximum_checkpoint_version=7,
        )


def test_persisted_initial_user_message_hash_mismatch_is_rejected() -> None:
    message = _message()
    message.content = {"text": "tampered"}

    with pytest.raises(AgentRuntimeContextError, match="content hash"):
        runtime_module._run_request(_run(), message, _claim())


def test_persisted_run_request_digest_mismatch_is_rejected() -> None:
    run = _run()
    run.purpose = "tampered purpose"

    with pytest.raises(AgentRuntimeContextError, match="request digest"):
        runtime_module._run_request(run, _message(), _claim())


def test_persisted_run_restores_effective_reasoning_effort() -> None:
    run = _run(
        requested_reasoning_effort=ReasoningEffort.MAX,
        effective_reasoning_effort=ReasoningEffort.MAX,
    )

    request = runtime_module._run_request(run, _message(), _claim())

    assert request.reasoning_effort is ReasoningEffort.MAX


def test_persisted_run_restores_effective_model_and_approval_policy() -> None:
    run = _run(
        requested_model="deepseek-reasoner",
        requested_approval_policy=ApprovalPolicy.ALWAYS_ASK,
    )
    message = _message(
        requested_model="deepseek-reasoner",
        effective_model="deepseek-reasoner",
        requested_approval_policy=ApprovalPolicy.ALWAYS_ASK,
        approval_policy=ApprovalPolicy.ALWAYS_ASK,
    )

    request = runtime_module._run_request(run, message, _claim())

    assert request.model == "deepseek-reasoner"
    assert request.approval_policy is ApprovalPolicy.ALWAYS_ASK


def test_input_response_checkpoint_binding_allows_retry_but_not_future_head() -> None:
    response = runtime_module._input_response_content(
        _input_response(checkpoint_version=7),
        pending_input=_pending_input(),
        maximum_checkpoint_version=9,
    )
    assert response["answers"] == {"experience": "Five years"}

    with pytest.raises(AgentRuntimeContextError, match="does not match"):
        runtime_module._input_response_content(
            _input_response(checkpoint_version=10),
            pending_input=_pending_input(),
            maximum_checkpoint_version=9,
        )


def test_revoked_user_authorization_never_calls_planner() -> None:
    request = runtime_module._run_request(_run(), _message(), _claim())
    authorization = runtime_module._authorization_snapshot(
        run=_run(),
        message=_message(),
        user=_user(),
        workspace=_workspace(),
        membership=_membership(role="reviewer"),
        claim=_claim(),
        settings=_settings(),
    )
    assert Permission.AGENT_RUN not in authorization.permissions
    planner = _NeverPlanner()
    graph = AgentQueryGraph(
        cast(Any, planner),
        F1B_TOOL_REGISTRY,
        ToolCallPipeline(F1B_TOOL_REGISTRY, ToolAdmissionService()),
        F1B_RUNTIME_CAPABILITIES,
    )

    state = asyncio.run(graph.ainvoke(request, authorization))

    assert state["terminal_reason"] == TerminalReason.DENIED.value
    assert state["error_code"] == "AGENT_PERMISSION_MISSING"
    assert planner.calls == 0


def test_current_authorization_port_observes_role_revocation() -> None:
    factory = _FakeSessionFactory(
        [
            (
                _run(),
                _message(),
                _user(),
                _workspace(),
                _membership(role="reviewer"),
            )
        ]
    )
    request = runtime_module._run_request(_run(), _message(), _claim())
    previous = runtime_module._authorization_snapshot(
        run=_run(),
        message=_message(),
        user=_user(),
        workspace=_workspace(),
        membership=_membership(role="owner"),
        claim=_claim(),
        settings=_settings(),
    )
    port = PostgresCurrentAgentAuthorizationPort(
        cast(AsyncSessionFactory, factory),
        _claim(),
        _settings(),
    )

    current = asyncio.run(port.refresh(request, previous))

    assert Permission.AGENT_RUN in previous.permissions
    assert Permission.AGENT_RUN not in current.permissions
    assert factory.sessions[0].rollback_count == 1
    assert factory.sessions[0].exited is True


def test_current_authorization_port_signals_concurrent_cancel_only() -> None:
    cancelling_run = _run()
    cancelling_run.status = AgentRunStatus.CANCELLING.value
    factory = _FakeSessionFactory([_row(run=cancelling_run)])
    request = runtime_module._run_request(_run(), _message(), _claim())
    previous = runtime_module._authorization_snapshot(
        run=_run(),
        message=_message(),
        user=_user(),
        workspace=_workspace(),
        membership=_membership(role="owner"),
        claim=_claim(),
        settings=_settings(),
    )
    port = PostgresCurrentAgentAuthorizationPort(
        cast(AsyncSessionFactory, factory),
        _claim(),
        _settings(),
    )

    with pytest.raises(
        AgentRunCancellationRequestedError,
        match="entered cancelling",
    ):
        asyncio.run(port.refresh(request, previous))

    paused_run = _run()
    paused_run.status = AgentRunStatus.PAUSED.value
    with pytest.raises(AgentRuntimeContextError, match="status changed"):
        runtime_module._run_request(paused_run, _message(), _claim())
    assert factory.sessions[0].rollback_count == 1
    assert factory.sessions[0].exited is True


def test_identity_binding_mismatch_fails_before_graph(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _FakeSessionFactory([_row(message=_message(actor_id="other-user"))])
    graph_built = False

    class _Graph:
        def __init__(self, *_args: object, **_kwargs: object) -> None:
            nonlocal graph_built
            graph_built = True

    monkeypatch.setattr(runtime_module, "AgentQueryGraph", _Graph)
    runner = DurableAgentGraphRunner(
        cast(AsyncSessionFactory, factory),
        lambda: cast(Any, object()),
        cast(Any, object()),
        _settings(),
    )

    with pytest.raises(AgentRuntimeContextError, match="actor binding"):
        asyncio.run(runner.run_attempt(_claim()))

    assert graph_built is False
    assert factory.sessions[0].exited is True


def test_api_key_and_unconfigured_development_actors_are_rejected() -> None:
    api_run = _run(actor_type="api_key", actor_id="key-1")
    api_message = _message(actor_type="api_key", actor_id="key-1")
    with pytest.raises(AgentRuntimeActorRejectedError, match="API key"):
        runtime_module._authorization_snapshot(
            run=api_run,
            message=api_message,
            user=None,
            workspace=_workspace(),
            membership=None,
            claim=_claim(),
            settings=_settings(),
        )

    dev_run = _run(actor_type="development", actor_id="dev:local")
    dev_message = _message(actor_type="development", actor_id="dev:local")
    with pytest.raises(AgentRuntimeActorRejectedError, match="local boundary"):
        runtime_module._authorization_snapshot(
            run=dev_run,
            message=dev_message,
            user=None,
            workspace=_workspace(),
            membership=None,
            claim=_claim(),
            settings=_settings(environment="production", auth_mode="dev_auto_login"),
        )


@pytest.mark.parametrize(
    ("terminal_reason", "unsafe_error", "expected_status", "expected_error"),
    [
        (TerminalReason.COMPLETED, None, AttemptOutcomeStatus.COMPLETED, None),
        (
            TerminalReason.WAITING_HUMAN,
            None,
            AttemptOutcomeStatus.FAILED,
            "AGENT_WAIT_BOUNDARY_INVALID",
        ),
        (
            TerminalReason.WAITING_AI,
            None,
            AttemptOutcomeStatus.FAILED,
            "AGENT_WAIT_BOUNDARY_INVALID",
        ),
        (
            TerminalReason.DENIED,
            "provider said token=secret",
            AttemptOutcomeStatus.FAILED,
            "AGENT_RUN_DENIED",
        ),
        (
            TerminalReason.BUDGET_EXHAUSTED,
            None,
            AttemptOutcomeStatus.FAILED,
            "AGENT_BUDGET_EXHAUSTED",
        ),
        (
            TerminalReason.FAILED,
            "PLANNER_PROVIDER_FAILED",
            AttemptOutcomeStatus.FAILED,
            "PLANNER_PROVIDER_FAILED",
        ),
    ],
)
def test_terminal_reason_mapping_returns_full_state_and_safe_error(
    terminal_reason: TerminalReason,
    unsafe_error: str | None,
    expected_status: AttemptOutcomeStatus,
    expected_error: str | None,
) -> None:
    state = _completed_state()
    state["terminal_reason"] = terminal_reason.value
    state["error_code"] = unsafe_error

    outcome = runtime_module._attempt_outcome(cast(Any, state))

    assert outcome.status is expected_status
    assert outcome.error == expected_error
    assert outcome.state == state
    assert outcome.budget == state["budget_state"]


def test_interrupt_with_pending_input_returns_checkpoint_bound_waiting_outcome() -> (
    None
):
    state = _completed_state()
    state.update(
        {
            "final_response": None,
            "terminal_reason": None,
            "pending_input": {
                "pending_input_id": "input-1",
                "pending_input_version": 1,
                "questions": [
                    {
                        "question_id": "experience",
                        "prompt": "Years of experience?",
                    }
                ],
            },
            "__interrupt__": [object()],
        }
    )

    outcome = runtime_module._attempt_outcome(
        cast(Any, state),
        checkpoint_head_version=11,
    )

    assert outcome.status is AttemptOutcomeStatus.WAITING
    assert outcome.error is None
    assert outcome.pending_input == AgentInputRequest.model_validate(
        state["pending_input"]
    ).model_dump(mode="json")
    assert outcome.checkpoint_head_version == 11
    assert outcome.final_response is None


def test_interrupt_without_checkpoint_bound_pending_input_is_rejected() -> None:
    state = _completed_state()
    state.update(
        {
            "final_response": None,
            "terminal_reason": None,
            "__interrupt__": [object()],
        }
    )

    with pytest.raises(AgentRuntimeContextError, match="invalid durable wait"):
        runtime_module._attempt_outcome(
            cast(Any, state),
            checkpoint_head_version=11,
        )


def test_cancelled_error_propagates_from_graph(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = _FakeSessionFactory([_row()])
    captures: dict[str, Any] = {}
    _install_execution_fakes(
        monkeypatch,
        factory=factory,
        states=iter([]),
        captures=captures,
        cancel=True,
    )
    runner = DurableAgentGraphRunner(
        cast(AsyncSessionFactory, factory),
        lambda: cast(Any, object()),
        cast(Any, object()),
        _settings(),
    )

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(runner.run_attempt(_claim()))
