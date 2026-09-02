"""Tests for the two workbench-facing Agent reads.

``listAgentSessions`` backs the task track and ``listAgentRunArtifacts`` backs
the artifact panel. Both are pure projections over already-persisted state, so
these tests focus on the three things that can actually go wrong: owner
scoping, cursor handling, and the receipt whitelist leaking Tool output.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import Request
from pydantic import ValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.dialects import postgresql

from artifex.agent.action_service import AgentActionService
from artifex.agent.artifacts import (
    AgentRunArtifact,
    AgentRunArtifactKind,
    AgentRunArtifactLink,
    AgentRunArtifactRelation,
    project_receipt_artifact,
    projected_tool_refs,
)
from artifex.agent.contracts import AgentBudget, BudgetState
from artifex.agent.control import (
    AgentRunNotFoundError,
    AgentRuntimeReadiness,
    AgentSessionCursorError,
    AgentSessionStateConflictError,
    RunControlService,
    _decode_session_cursor,
    _encode_session_cursor,
)
from artifex.api.routers.agent import (
    archive_agent_session,
    get_agent_runtime_readiness,
    list_agent_run_artifacts,
    list_agent_sessions,
    pin_agent_session,
)
from artifex.api.schemas.agent import AgentRuntimeReadinessData
from artifex.identity.permissions import WorkspaceRole
from artifex.models.agent_action import AgentToolReceipt
from artifex.identity.types import Principal, WorkspaceContext
from artifex.storage.postgres.agent import (
    AgentControlRepository,
    AgentSessionRunRollup,
)
from artifex.storage.postgres.agent_actions import AgentActionRepository


NOW = datetime(2026, 8, 13, 8, 0, tzinfo=UTC)


def _request() -> MagicMock:
    request = MagicMock(spec=Request)
    request.state.principal = Principal(
        auth_kind="session",
        actor_id="user_001",
        user_id="user_001",
    )
    request.state.workspace_context = WorkspaceContext(
        workspace_id="ws_default",
        organization_id="org_default",
        role=WorkspaceRole.OWNER,
        reviewer_can_run_agent=False,
    )
    return request


def _session_row(
    session_id: str,
    *,
    updated_at: datetime,
    pinned_at: datetime | None = None,
    archived_at: datetime | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        session_id=session_id,
        workspace_id="ws_default",
        owner_actor_type="user",
        owner_actor_id="user_001",
        title=f"任务 {session_id}",
        pinned_at=pinned_at,
        archived_at=archived_at,
        created_at=NOW,
        updated_at=updated_at,
    )


def _run_row(
    run_id: str,
    session_id: str,
    *,
    status: str = "running",
) -> SimpleNamespace:
    return SimpleNamespace(
        run_id=run_id,
        session_id=session_id,
        workspace_id="ws_default",
        workflow_name="job_research",
        workflow_version="1",
        purpose="发现新兴岗位",
        status=status,
        event_sequence=7,
        budget_state=BudgetState().model_dump(),
        budget_limits=AgentBudget().model_dump(),
        terminal_reason=None,
        error_code=None,
        started_at=NOW,
        finished_at=None,
        created_at=NOW,
        updated_at=NOW,
    )


def _rollup(
    session_id: str,
    *,
    run_count: int,
    active_run_count: int,
    latest: str | None,
) -> AgentSessionRunRollup:
    return AgentSessionRunRollup(
        session_id=session_id,
        run_count=run_count,
        active_run_count=active_run_count,
        latest_run=_run_row(latest, session_id) if latest else None,
    )


def _service(repository: MagicMock) -> RunControlService:
    return RunControlService(
        repository,
        MagicMock(),
        AgentRuntimeReadiness(),
    )


# --------------------------------------------------------------------------
# listAgentSessions — service
# --------------------------------------------------------------------------


def test_session_page_reports_active_runs_and_newest_run_per_session() -> None:
    repository = MagicMock(spec=AgentControlRepository)
    repository.list_sessions_for_owner = AsyncMock(
        return_value=(_session_row("agsess_1", updated_at=NOW),)
    )
    repository.summarize_runs_for_sessions = AsyncMock(
        return_value=(
            _rollup("agsess_1", run_count=3, active_run_count=1, latest="run_new"),
        )
    )

    page = asyncio.run(
        _service(repository).list_sessions(
            workspace_id="ws_default",
            actor_type="user",
            actor_id="user_001",
            cursor=None,
            limit=30,
        )
    )

    item = page.items[0]
    assert item.run_count == 3
    assert item.active_run_count == 1
    assert item.latest_run is not None
    assert item.latest_run.run_id == "run_new"
    assert page.has_more is False
    assert page.next_cursor is None


def test_session_page_asks_the_database_for_the_four_terminal_statuses() -> None:
    """``active_run_count`` is now a SQL ``FILTER``, so the status vocabulary
    is a contract with the repository rather than a Python-side comparison."""

    repository = MagicMock(spec=AgentControlRepository)
    repository.list_sessions_for_owner = AsyncMock(
        return_value=(_session_row("agsess_1", updated_at=NOW),)
    )
    repository.summarize_runs_for_sessions = AsyncMock(return_value=())

    asyncio.run(
        _service(repository).list_sessions(
            workspace_id="ws_default",
            actor_type="user",
            actor_id="user_001",
            cursor=None,
            limit=30,
        )
    )

    call = repository.summarize_runs_for_sessions.await_args.kwargs
    assert call["session_ids"] == ("agsess_1",)
    assert call["terminal_statuses"] == (
        "cancelled",
        "completed",
        "failed",
        "manual_repair",
    )


def test_session_page_without_runs_reports_no_latest_run() -> None:
    repository = MagicMock(spec=AgentControlRepository)
    repository.list_sessions_for_owner = AsyncMock(
        return_value=(_session_row("agsess_empty", updated_at=NOW),)
    )
    repository.summarize_runs_for_sessions = AsyncMock(return_value=())

    page = asyncio.run(
        _service(repository).list_sessions(
            workspace_id="ws_default",
            actor_type="user",
            actor_id="user_001",
            cursor=None,
            limit=30,
        )
    )

    assert page.items[0].latest_run is None
    assert page.items[0].run_count == 0
    assert page.items[0].active_run_count == 0


def test_session_page_scopes_query_to_caller_and_over_fetches_by_one() -> None:
    repository = MagicMock(spec=AgentControlRepository)
    repository.list_sessions_for_owner = AsyncMock(return_value=())
    repository.summarize_runs_for_sessions = AsyncMock(return_value=())

    asyncio.run(
        _service(repository).list_sessions(
            workspace_id="ws_default",
            actor_type="user",
            actor_id="user_001",
            cursor=None,
            limit=30,
        )
    )

    repository.list_sessions_for_owner.assert_awaited_once_with(
        workspace_id="ws_default",
        actor_type="user",
        actor_id="user_001",
        include_archived=False,
        before_pinned=None,
        before_updated_at=None,
        before_session_id=None,
        # limit + 1 is what lets has_more be answered without a count query.
        limit=31,
    )


def test_session_page_emits_cursor_only_when_more_pages_remain() -> None:
    repository = MagicMock(spec=AgentControlRepository)
    older = NOW - timedelta(minutes=5)
    repository.list_sessions_for_owner = AsyncMock(
        return_value=(
            _session_row("agsess_1", updated_at=NOW),
            _session_row("agsess_2", updated_at=older),
        )
    )
    repository.summarize_runs_for_sessions = AsyncMock(return_value=())

    page = asyncio.run(
        _service(repository).list_sessions(
            workspace_id="ws_default",
            actor_type="user",
            actor_id="user_001",
            cursor=None,
            limit=1,
        )
    )

    assert page.has_more is True
    assert len(page.items) == 1
    assert page.next_cursor is not None
    # The cursor must point at the last returned row, not the peeked one.
    assert _decode_session_cursor(page.next_cursor) == (False, NOW, "agsess_1")


def test_session_page_cursor_is_forwarded_as_a_keyset_bound() -> None:
    repository = MagicMock(spec=AgentControlRepository)
    repository.list_sessions_for_owner = AsyncMock(return_value=())
    repository.summarize_runs_for_sessions = AsyncMock(return_value=())
    cursor = _encode_session_cursor(NOW, "agsess_1")

    asyncio.run(
        _service(repository).list_sessions(
            workspace_id="ws_default",
            actor_type="user",
            actor_id="user_001",
            cursor=cursor,
            limit=10,
        )
    )

    call = repository.list_sessions_for_owner.await_args.kwargs
    assert call["before_pinned"] is False
    assert call["before_updated_at"] == NOW
    assert call["before_session_id"] == "agsess_1"


@pytest.mark.parametrize(
    "cursor",
    [
        "not-base64!!",
        # Valid base64, but not a cursor payload.
        "YWJj",
        # Timestamp without a session id.
        _encode_session_cursor(NOW, "").replace("=", ""),
        # Naive timestamp: ordering against a tz-aware column is undefined.
        "MjAyNi0wOC0xM1QwODowMDowMHxhZ3Nlc3NfMQ",
    ],
)
def test_session_cursor_rejects_payloads_it_did_not_produce(cursor: str) -> None:
    with pytest.raises(AgentSessionCursorError):
        _decode_session_cursor(cursor)


def test_session_cursor_round_trips() -> None:
    assert _decode_session_cursor(_encode_session_cursor(NOW, "agsess_1")) == (
        False,
        NOW,
        "agsess_1",
    )
    assert _decode_session_cursor(
        _encode_session_cursor(NOW, "agsess_1", pinned=True)
    ) == (True, NOW, "agsess_1")


# --------------------------------------------------------------------------
# Agent Session pin/archive lifecycle
# --------------------------------------------------------------------------


def test_pin_session_is_owner_scoped_and_preserves_activity_time() -> None:
    repository = MagicMock(spec=AgentControlRepository)
    row = _session_row("agsess_1", updated_at=NOW)
    repository.get_session_for_owner = AsyncMock(return_value=row)
    repository.flush = AsyncMock()

    result = asyncio.run(
        _service(repository).set_session_pinned(
            workspace_id="ws_default",
            actor_type="user",
            actor_id="user_001",
            session_id="agsess_1",
            pinned=True,
        )
    )

    repository.get_session_for_owner.assert_awaited_once_with(
        workspace_id="ws_default",
        session_id="agsess_1",
        actor_type="user",
        actor_id="user_001",
        for_update=True,
    )
    assert result.pinned_at is not None
    assert result.updated_at == NOW
    assert row.updated_at == NOW


def test_archiving_session_clears_pin_without_deleting_history() -> None:
    repository = MagicMock(spec=AgentControlRepository)
    row = _session_row("agsess_1", updated_at=NOW, pinned_at=NOW)
    repository.get_session_for_owner = AsyncMock(return_value=row)
    repository.get_nonterminal_run_for_session = AsyncMock(return_value=None)
    repository.flush = AsyncMock()

    result = asyncio.run(
        _service(repository).set_session_archived(
            workspace_id="ws_default",
            actor_type="user",
            actor_id="user_001",
            session_id="agsess_1",
            archived=True,
        )
    )

    assert result.archived_at is not None
    assert result.pinned_at is None
    assert row.updated_at == NOW


def test_running_session_cannot_be_archived() -> None:
    repository = MagicMock(spec=AgentControlRepository)
    row = _session_row("agsess_1", updated_at=NOW)
    repository.get_session_for_owner = AsyncMock(return_value=row)
    repository.get_nonterminal_run_for_session = AsyncMock(
        return_value=_run_row("run_1", "agsess_1")
    )

    with pytest.raises(AgentSessionStateConflictError):
        asyncio.run(
            _service(repository).set_session_archived(
                workspace_id="ws_default",
                actor_type="user",
                actor_id="user_001",
                session_id="agsess_1",
                archived=True,
            )
        )


def test_archived_session_cannot_be_pinned() -> None:
    repository = MagicMock(spec=AgentControlRepository)
    row = _session_row("agsess_1", updated_at=NOW, archived_at=NOW)
    repository.get_session_for_owner = AsyncMock(return_value=row)

    with pytest.raises(AgentSessionStateConflictError):
        asyncio.run(
            _service(repository).set_session_pinned(
                workspace_id="ws_default",
                actor_type="user",
                actor_id="user_001",
                session_id="agsess_1",
                pinned=True,
            )
        )


# --------------------------------------------------------------------------
# listAgentSessions — Run rollup query shape
# --------------------------------------------------------------------------


def _captured_rollup_statements() -> list[str]:
    """Compile both statements ``summarize_runs_for_sessions`` issues."""

    captured: list[Any] = []

    class _Rows:
        def __iter__(self):
            return iter(
                [
                    SimpleNamespace(
                        session_id="agsess_1",
                        run_count=4,
                        active_run_count=1,
                    )
                ]
            )

    class _Scalars:
        def __iter__(self):
            return iter([_run_row("run_new", "agsess_1")])

    session = MagicMock()

    async def _execute(statement: Any) -> _Rows:
        captured.append(statement)
        return _Rows()

    async def _scalars(statement: Any) -> _Scalars:
        captured.append(statement)
        return _Scalars()

    session.execute = _execute
    session.scalars = _scalars

    rollups = asyncio.run(
        AgentControlRepository(session).summarize_runs_for_sessions(
            workspace_id="ws_default",
            session_ids=("agsess_1", "agsess_2"),
            terminal_statuses=("cancelled", "completed", "failed", "manual_repair"),
        )
    )

    assert len(rollups) == 1
    assert rollups[0].run_count == 4
    assert rollups[0].active_run_count == 1
    assert rollups[0].latest_run is not None
    assert rollups[0].latest_run.run_id == "run_new"
    # A Session with no Runs at all is simply absent rather than fabricated.
    assert [rollup.session_id for rollup in rollups] == ["agsess_1"]

    return [
        str(
            statement.compile(
                dialect=postgresql.dialect(),
                compile_kwargs={"literal_binds": True},
            )
        )
        for statement in captured
    ]


def test_session_run_rollup_counts_in_sql_instead_of_hydrating_every_run() -> None:
    """One Session may carry arbitrarily many Runs.

    Materialising all of them to derive two integers made the cost of a Session
    page unbounded, so the counters are a single grouped aggregate.
    """

    counts, _ = _captured_rollup_statements()

    assert "GROUP BY agent_runs.session_id" in counts
    assert (
        "count(*) FILTER (WHERE (agent_runs.status NOT IN "
        "('cancelled', 'completed', 'failed', 'manual_repair')))" in counts
    )
    assert "agent_runs.session_id IN ('agsess_1', 'agsess_2')" in counts
    # Only the grouping key and the two aggregates are selected.
    assert "agent_runs.purpose" not in counts


def test_session_run_rollup_reads_one_newest_run_per_session() -> None:
    _, latest = _captured_rollup_statements()

    assert "DISTINCT ON (agent_runs.session_id)" in latest
    # DISTINCT ON keeps the first row per group, so session_id has to lead the
    # ORDER BY and the newest-first tiebreak has to follow it unchanged.
    assert (
        "ORDER BY agent_runs.session_id, agent_runs.created_at DESC, "
        "agent_runs.run_id DESC" in latest
    )


def test_session_run_rollup_skips_both_queries_for_an_empty_page() -> None:
    session = MagicMock()
    session.execute = AsyncMock(side_effect=AssertionError("must not query"))
    session.scalars = AsyncMock(side_effect=AssertionError("must not query"))

    assert (
        asyncio.run(
            AgentControlRepository(session).summarize_runs_for_sessions(
                workspace_id="ws_default",
                session_ids=(),
                terminal_statuses=("completed",),
            )
        )
        == ()
    )


# --------------------------------------------------------------------------
# listAgentSessions — router
# --------------------------------------------------------------------------


def test_list_sessions_route_uses_server_owned_identity() -> None:
    service = MagicMock(spec=RunControlService)
    service.list_sessions = AsyncMock(
        return_value=SimpleNamespace(
            items=(
                SimpleNamespace(
                    session_id="agsess_1",
                    workspace_id="ws_default",
                    created_by_actor_id="user_001",
                    title="发现新兴岗位 · AI 方向",
                    pinned_at=NOW,
                    archived_at=None,
                    run_count=1,
                    active_run_count=1,
                    latest_run=SimpleNamespace(
                        run_id="agent_run_001",
                        session_id="agsess_1",
                        workflow_name="job_research",
                        workflow_version="1",
                        purpose="发现新兴岗位",
                        status="running",
                        last_event_sequence=7,
                        budget_usage=BudgetState(),
                        terminal_reason=None,
                        error_code=None,
                        started_at=NOW,
                        finished_at=None,
                        created_at=NOW,
                        updated_at=NOW,
                    ),
                    created_at=NOW,
                    updated_at=NOW,
                ),
            ),
            next_cursor=None,
            has_more=False,
        )
    )

    result = asyncio.run(
        list_agent_sessions(_request(), service, cursor=None, limit=30)
    )

    service.list_sessions.assert_awaited_once_with(
        workspace_id="ws_default",
        actor_type="user",
        actor_id="user_001",
        cursor=None,
        limit=30,
        archived=False,
    )
    item = result["data"]["items"][0]
    assert item["session_id"] == "agsess_1"
    assert item["active_run_count"] == 1
    assert item["latest_run"]["run_id"] == "agent_run_001"
    assert item["latest_run"]["status"] == "running"
    assert result["data"]["next_cursor"] is None
    assert result["data"]["has_more"] is False


def test_list_sessions_route_maps_bad_cursor_to_400() -> None:
    service = MagicMock(spec=RunControlService)
    service.list_sessions = AsyncMock(side_effect=AgentSessionCursorError())

    result = asyncio.run(
        list_agent_sessions(_request(), service, cursor="broken", limit=30)
    )

    assert isinstance(result, JSONResponse)
    assert result.status_code == 400
    assert json.loads(result.body)["error"]["code"] == "AGENT_SESSION_CURSOR_INVALID"


def test_pin_session_route_uses_server_owned_identity() -> None:
    service = MagicMock(spec=RunControlService)
    service.set_session_pinned = AsyncMock(
        return_value=SimpleNamespace(
            session_id="agsess_1",
            workspace_id="ws_default",
            created_by_actor_id="user_001",
            title="置顶任务",
            created_at=NOW,
            updated_at=NOW,
            pinned_at=NOW,
            archived_at=None,
            configuration=None,
        )
    )

    result = asyncio.run(pin_agent_session("agsess_1", _request(), service))

    service.set_session_pinned.assert_awaited_once_with(
        workspace_id="ws_default",
        actor_type="user",
        actor_id="user_001",
        session_id="agsess_1",
        pinned=True,
    )
    assert result["data"]["pinned_at"] == "2026-08-13T08:00:00Z"


def test_archive_session_route_maps_running_conflict_to_409() -> None:
    service = MagicMock(spec=RunControlService)
    service.set_session_archived = AsyncMock(
        side_effect=AgentSessionStateConflictError("运行中的 Agent 会话不能归档")
    )

    result = asyncio.run(archive_agent_session("agsess_1", _request(), service))

    assert isinstance(result, JSONResponse)
    assert result.status_code == 409
    assert json.loads(result.body)["error"]["code"] == "AGENT_SESSION_STATE_CONFLICT"


# --------------------------------------------------------------------------
# getAgentRuntimeReadiness
# --------------------------------------------------------------------------


def test_readiness_route_reports_a_fully_probed_runtime_as_accepting() -> None:
    readiness = AgentRuntimeReadiness()
    readiness.mark_runtime_ready()

    result = asyncio.run(get_agent_runtime_readiness(_request(), readiness))

    assert result["data"]["accepts_runs"] is True
    assert result["data"]["missing_components"] == []
    assert result["data"]["backend_version"]
    assert result["data"]["node"]
    assert {item["component"] for item in result["data"]["components"]} == {
        "agent_worker",
        "postgres_checkpointer",
        "run_lease",
    }
    assert all(item["ready"] for item in result["data"]["components"])


def test_readiness_route_names_every_component_still_missing() -> None:
    """A worker that exits mid-process flips the bit back to false.

    Before this route existed the workbench had no way to see that, so it kept
    rendering a live composer and the user only learned about it from a 503.
    """

    readiness = AgentRuntimeReadiness()
    readiness.mark_checkpointer_ready()

    result = asyncio.run(get_agent_runtime_readiness(_request(), readiness))

    assert result["data"]["accepts_runs"] is False
    assert result["data"]["missing_components"] == ["agent_worker", "run_lease"]
    components = {
        item["component"]: item for item in result["data"]["components"]
    }
    assert components["postgres_checkpointer"]["ready"] is True
    assert components["agent_worker"]["ready"] is False
    assert components["run_lease"]["ready"] is False


def test_readiness_route_starts_closed_before_any_probe() -> None:
    result = asyncio.run(
        get_agent_runtime_readiness(_request(), AgentRuntimeReadiness())
    )

    assert result["data"]["accepts_runs"] is False
    assert result["data"]["missing_components"] == [
        "agent_worker",
        "postgres_checkpointer",
        "run_lease",
    ]


def test_readiness_response_schema_only_admits_known_components() -> None:
    """The component vocabulary is part of the published contract."""

    with pytest.raises(ValidationError):
        AgentRuntimeReadinessData(
            accepts_runs=False,
            missing_components=["qdrant"],
        )


# --------------------------------------------------------------------------
# listAgentRunArtifacts — router and service
# --------------------------------------------------------------------------


def test_list_run_artifacts_route_projects_links_and_attributes() -> None:
    service = MagicMock(spec=AgentActionService)
    service.list_run_artifacts = AsyncMock(
        return_value=(
            AgentRunArtifact(
                artifact_kind=AgentRunArtifactKind.MATCH_REPORT,
                artifact_id="match_001",
                invocation_id="aginv_001",
                action_id="agact_001",
                tool_name="matching.create_match",
                tool_version="1",
                attributes={"overall_score": 0.76},
                links=(
                    AgentRunArtifactLink(
                        relation=AgentRunArtifactRelation.JOB,
                        target_id="job_001",
                    ),
                ),
                produced_at=NOW,
            ),
        )
    )

    result = asyncio.run(
        list_agent_run_artifacts("agent_run_001", _request(), service, limit=50)
    )

    service.list_run_artifacts.assert_awaited_once_with(
        workspace_id="ws_default",
        actor_type="user",
        actor_id="user_001",
        run_id="agent_run_001",
        limit=50,
    )
    item = result["data"]["items"][0]
    assert item["artifact_kind"] == "match_report"
    assert item["artifact_id"] == "match_001"
    assert item["attributes"] == {"overall_score": 0.76}
    assert item["links"] == [{"relation": "job", "target_id": "job_001"}]


def test_list_run_artifacts_route_hides_foreign_run_as_not_found() -> None:
    service = MagicMock(spec=AgentActionService)
    service.list_run_artifacts = AsyncMock(side_effect=AgentRunNotFoundError())

    result = asyncio.run(
        list_agent_run_artifacts("other_run", _request(), service, limit=50)
    )

    assert isinstance(result, JSONResponse)
    assert result.status_code == 404
    assert json.loads(result.body)["error"]["code"] == "AGENT_RUN_NOT_FOUND"


# --------------------------------------------------------------------------
# listAgentRunArtifacts — receipt query shape
# --------------------------------------------------------------------------


def _captured_receipt_statement() -> str:
    """Compile the statement ``list_owned_run_receipts`` actually issues."""

    captured: list[object] = []

    class _Result:
        def all(self) -> list[object]:
            return []

    session = MagicMock()
    session.scalar = AsyncMock(return_value="agent_run_001")

    async def _execute(statement: object) -> _Result:
        captured.append(statement)
        return _Result()

    session.execute = _execute

    asyncio.run(
        AgentActionRepository(session).list_owned_run_receipts(
            workspace_id="ws_default",
            run_id="agent_run_001",
            actor_type="user",
            actor_id="user_001",
            limit=50,
        )
    )

    assert len(captured) == 1
    return str(
        captured[0].compile(  # type: ignore[attr-defined]
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )


def test_receipt_query_narrows_both_sides_of_the_join_to_one_run() -> None:
    """The receipt table grows with every approved Tool call in the Workspace.

    Filtering only the invocation side is correct but leaves the join to scan
    receipts, because ``ix_agent_tool_receipts_run_status`` is keyed on
    ``(workspace_id, run_id, status, ...)``. The composite foreign key on
    ``(workspace_id, run_id, invocation_id)`` makes the extra predicate
    redundant for correctness and decisive for the plan.
    """

    sql = _captured_receipt_statement()

    assert "agent_tool_invocations.run_id = 'agent_run_001'" in sql
    assert "agent_tool_receipts.run_id = 'agent_run_001'" in sql
    assert "agent_tool_receipts.workspace_id = 'ws_default'" in sql
    assert "agent_tool_receipts.status = 'succeeded'" in sql
    assert "LIMIT 50" in sql


def test_receipt_index_covers_the_artifact_query_in_order() -> None:
    index = {
        item.name: item for item in AgentToolReceipt.__table__.indexes
    }["ix_agent_tool_receipts_run_status"]

    # Equality columns first, then the ORDER BY tuple: this is the order the
    # projection query reads them in.
    assert [column.name for column in index.columns] == [
        "workspace_id",
        "run_id",
        "status",
        "completed_at",
        "receipt_id",
    ]
    assert index.unique is False


def _action_service(repository: MagicMock) -> AgentActionService:
    return AgentActionService(
        repository,
        MagicMock(),
        MagicMock(),
        MagicMock(),
        AgentRuntimeReadiness(),
        environment="test",
        auth_mode="session",
        dev_workspace_id="ws_default",
    )


def test_artifact_service_raises_not_found_rather_than_returning_empty() -> None:
    """A Run the caller does not own must not be distinguishable from a Run
    that simply produced nothing."""

    repository = MagicMock(spec=AgentActionRepository)
    repository.list_owned_run_receipts = AsyncMock(return_value=None)

    with pytest.raises(AgentRunNotFoundError):
        asyncio.run(
            _action_service(repository).list_run_artifacts(
                workspace_id="ws_default",
                actor_type="user",
                actor_id="user_001",
                run_id="other_run",
                limit=50,
            )
        )


def test_artifact_service_returns_empty_for_a_read_only_run() -> None:
    repository = MagicMock(spec=AgentActionRepository)
    repository.list_owned_run_receipts = AsyncMock(return_value=())

    artifacts = asyncio.run(
        _action_service(repository).list_run_artifacts(
            workspace_id="ws_default",
            actor_type="user",
            actor_id="user_001",
            run_id="agent_run_001",
            limit=50,
        )
    )

    assert artifacts == ()


def test_artifact_service_drops_receipts_with_no_registered_projection() -> None:
    repository = MagicMock(spec=AgentActionRepository)
    repository.list_owned_run_receipts = AsyncMock(
        return_value=(
            (
                SimpleNamespace(
                    invocation_id="aginv_1",
                    tool_name="jobs.search",
                    tool_version="1",
                ),
                SimpleNamespace(
                    action_id="agact_1",
                    output={"items": []},
                    completed_at=NOW,
                ),
            ),
            (
                SimpleNamespace(
                    invocation_id="aginv_2",
                    tool_name="graphs.generate_job",
                    tool_version="1",
                ),
                SimpleNamespace(
                    action_id="agact_2",
                    output={
                        "job_id": "job_001",
                        "job_version_id": "jobver_001",
                        "status": "queued",
                    },
                    completed_at=NOW,
                ),
            ),
        )
    )

    artifacts = asyncio.run(
        _action_service(repository).list_run_artifacts(
            workspace_id="ws_default",
            actor_type="user",
            actor_id="user_001",
            run_id="agent_run_001",
            limit=50,
        )
    )

    assert [artifact.artifact_id for artifact in artifacts] == ["job_001"]


# --------------------------------------------------------------------------
# Receipt projection whitelist
# --------------------------------------------------------------------------


def _project(tool: str, output: object, version: str = "1") -> AgentRunArtifact | None:
    return project_receipt_artifact(
        tool_name=tool,
        tool_version=version,
        action_id="agact_1",
        invocation_id="aginv_1",
        output=output,  # type: ignore[arg-type]
        produced_at=NOW,
    )


def test_projection_registry_covers_only_reviewed_write_tools() -> None:
    assert projected_tool_refs() == (
        "data_sources.create@1",
        "emerging_jobs.analyze@1",
        "graphs.generate_job@1",
        "job_postings.import@1",
        "matching.create_match@1",
    )


@pytest.mark.parametrize(
    ("tool", "version"),
    [
        ("jobs.search", "1"),
        ("web.search", "1"),
        # A future version of a registered Tool must be reviewed before it
        # projects anything.
        ("graphs.generate_job", "2"),
    ],
)
def test_projection_ignores_unregistered_tools(tool: str, version: str) -> None:
    assert _project(tool, {"job_id": "job_001"}, version=version) is None


def test_projection_requires_an_identifier() -> None:
    assert _project("graphs.generate_job", {"status": "queued"}) is None
    assert _project("graphs.generate_job", {"job_id": ""}) is None
    assert _project("graphs.generate_job", {"job_id": 12}) is None
    assert _project("graphs.generate_job", None) is None


def test_projection_never_forwards_unlisted_output_fields() -> None:
    artifact = _project(
        "matching.create_match",
        {
            "match_id": "match_001",
            "overall_score": 0.76,
            # None of the following are on the whitelist.
            "resume_snippet": "候选人手机号 13800000000",
            "internal_debug": {"prompt": "secret"},
            "raw_evidence": ["e1", "e2"],
        },
    )

    assert artifact is not None
    assert set(artifact.attributes) == {"overall_score"}


def test_projection_keeps_a_flat_numeric_mapping_but_drops_nested_values() -> None:
    artifact = _project(
        "matching.create_match",
        {
            "match_id": "match_001",
            "dimension_scores": {"skill": 0.82, "nested": {"x": 1}, "text": "no"},
            "match_level": ["not", "a", "scalar"],
            "matched_skill_count": 14,
        },
    )

    assert artifact is not None
    assert artifact.attributes["dimension_scores"] == {"skill": 0.82}
    assert "match_level" not in artifact.attributes
    assert artifact.attributes["matched_skill_count"] == 14


def test_projection_builds_deduplicated_links() -> None:
    artifact = _project(
        "matching.create_match",
        {
            "match_id": "match_001",
            # target_job_id and job_version_id both map to a link; a repeated
            # id under the same relation must not double up.
            "target_job_id": "job_001",
            "job_version_id": "job_001",
            "resume_id": "resume_001",
        },
    )

    assert artifact is not None
    assert artifact.links == (
        AgentRunArtifactLink(
            relation=AgentRunArtifactRelation.JOB,
            target_id="job_001",
        ),
        AgentRunArtifactLink(
            relation=AgentRunArtifactRelation.JOB_VERSION,
            target_id="job_001",
        ),
        AgentRunArtifactLink(
            relation=AgentRunArtifactRelation.RESUME,
            target_id="resume_001",
        ),
    )


def test_projection_skips_links_whose_target_is_missing() -> None:
    artifact = _project(
        "matching.create_match",
        {"match_id": "match_001", "target_job_id": "job_001"},
    )

    assert artifact is not None
    assert [link.relation for link in artifact.links] == [
        AgentRunArtifactRelation.JOB
    ]


def test_projection_maps_each_registered_tool_to_its_artifact_kind() -> None:
    cases = {
        ("emerging_jobs.analyze", "discovery_run_id"): (
            AgentRunArtifactKind.EMERGING_ROLE_ANALYSIS
        ),
        ("graphs.generate_job", "job_id"): AgentRunArtifactKind.JOB_GRAPH,
        ("matching.create_match", "match_id"): AgentRunArtifactKind.MATCH_REPORT,
        ("job_postings.import", "task_id"): (
            AgentRunArtifactKind.JOB_POSTING_IMPORT
        ),
        ("data_sources.create", "source_id"): AgentRunArtifactKind.DATA_SOURCE,
    }

    for (tool, identifier_field), kind in cases.items():
        artifact = _project(tool, {identifier_field: "entity_001"})
        assert artifact is not None, tool
        assert artifact.artifact_kind is kind
        assert artifact.artifact_id == "entity_001"
