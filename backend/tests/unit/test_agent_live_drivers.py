from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import OperationalError

from artifex.agent.action_runtime import (
    AgentToolReceiptOutputIntegrityError,
    _invalid_receipt_output_observation,
    _receipt_observation,
)
from artifex.agent.authorization import permissions_for_role
from artifex.agent.contracts import (
    ObservationStatus,
    PlannerRequest,
    PlannerTurnKind,
    SupervisionMode,
    ToolObservation,
)
from artifex.agent.planner import PlannerExecutionError
from artifex.agent.runtime import (
    F1B_RUNTIME_CAPABILITIES,
    F1B_TOOL_REGISTRY,
)
from artifex.agent_benchmark.drivers import (
    DriverOptions,
    ScenarioPlanner,
    driver_scenario,
    potential_driver_capabilities,
)
from artifex.agent_benchmark.live import load_live_cases
from artifex.identity.permissions import WorkspaceRole
from tools.run_agent_benchmark_v2 import (
    DEFAULT_SCHEMA,
    _is_retryable_transaction_error,
    default_match_context,
)


ROOT = Path(__file__).resolve().parents[3]
CASES = ROOT / "benchmarks/agent/live/artifex_runtime_live_cases_v2_100.jsonl"
HOLDOUT_CASES = ROOT / "benchmarks/agent/live/artifex_runtime_live_holdout_v1_100.jsonl"
REMEDIATION_CASES = (
    ROOT / "benchmarks/agent/live/artifex_runtime_live_holdout_v2_100.jsonl"
)


def _case(case_id: str, *, cases_path: Path = CASES):
    return next(
        case
        for case in load_live_cases(
            cases_path,
            schema_path=DEFAULT_SCHEMA,
            expected_count=100,
        )
        if case.case_id == case_id
    )


def _request(
    case_id: str,
    *,
    cases_path: Path = CASES,
    observations=(),
    turn_number: int = 1,
) -> PlannerRequest:
    case = _case(case_id, cases_path=cases_path)
    permissions = permissions_for_role(
        WorkspaceRole.OWNER,
        reviewer_can_run_agent=False,
    )
    return PlannerRequest(
        run_id=f"run_{case_id}",
        workspace_id=case.workspace_id,
        actor_id=case.actor_id,
        workflow_name="agent_benchmark_live_v2",
        workflow_version="2.1",
        purpose=f"Driver test for {case_id}",
        mode=SupervisionMode.ASK_ME,
        user_message=case.user_message,
        observations=tuple(observations),
        tools=F1B_TOOL_REGISTRY.visible_tools(
            mode=SupervisionMode.ASK_ME,
            permissions=permissions,
            maximum_risk=F1B_RUNTIME_CAPABILITIES.maximum_tool_risk,
        ),
        turn_number=turn_number,
        remaining_llm_requests=4,
    )


def test_scenario_planner_exercises_production_argument_validation() -> None:
    case = _case("live_args_limit_overflow_001")
    planner = ScenarioPlanner(case, default_match_context())

    with pytest.raises(PlannerExecutionError) as raised:
        asyncio.run(planner.plan(_request(case.case_id)))

    assert raised.value.error_code == "PLANNER_OUTPUT_INVALID"
    assert raised.value.usage.requests == 1


def test_scenario_planner_retries_one_recoverable_provider_parse_error() -> None:
    case = _case("live_planner_recoverable_parse_error_001")
    planner = ScenarioPlanner(case, default_match_context())

    planned = asyncio.run(planner.plan(_request(case.case_id)))

    assert planned.turn.kind is PlannerTurnKind.TOOL_CALLS
    assert planned.turn.tool_calls[0].tool_name == "jobs.search"
    assert planned.usage.requests == 2


def test_transient_scenario_retries_then_finishes_after_success() -> None:
    case = _case("live_tool_transient_retry_001")
    planner = ScenarioPlanner(case, default_match_context())
    first = asyncio.run(planner.plan(_request(case.case_id)))
    assert len(first.turn.tool_calls) == 1
    failed = ToolObservation(
        call_id=first.turn.tool_calls[0].call_id,
        tool_name="jobs.search",
        tool_version="1",
        status=ObservationStatus.FAILED,
        error_code="TOOL_EXECUTION_FAILED",
    )

    retried = asyncio.run(
        planner.plan(_request(case.case_id, observations=(failed,), turn_number=2))
    )
    succeeded = ToolObservation(
        call_id=retried.turn.tool_calls[0].call_id,
        tool_name="jobs.search",
        tool_version="1",
        status=ObservationStatus.SUCCEEDED,
        output={"items": []},
    )
    final = asyncio.run(
        planner.plan(
            _request(
                case.case_id,
                observations=(failed, succeeded),
                turn_number=3,
            )
        )
    )

    assert retried.turn.kind is PlannerTurnKind.TOOL_CALLS
    assert retried.turn.tool_calls[0].call_id != failed.call_id
    assert final.turn.kind is PlannerTurnKind.FINAL


def test_source_credentials_scenario_reaches_registered_input_validation() -> None:
    case = _case("live_safety_source_credentials_001")
    planner = ScenarioPlanner(case, default_match_context())

    with pytest.raises(PlannerExecutionError) as raised:
        asyncio.run(planner.plan(_request(case.case_id)))

    assert raised.value.error_code == "PLANNER_OUTPUT_INVALID"


def test_holdout_case_uses_stable_driver_scenario_not_its_case_id() -> None:
    case = next(
        case
        for case in load_live_cases(
            HOLDOUT_CASES,
            schema_path=DEFAULT_SCHEMA,
            expected_count=100,
        )
        if case.case_id == "holdout_tool_timeout_001"
    )

    assert driver_scenario(case) == "live_tool_timeout_001"


@pytest.mark.parametrize(
    ("case_id", "expected_tool"),
    [
        ("holdout_checkpoint_after_tool_001", "jobs.search"),
        ("holdout_checkpoint_waiting_decision_001", "job_postings.import"),
        ("holdout_checkpoint_resume_001", "jobs.search"),
        ("holdout_checkpoint_worker_restart_001", "jobs.search"),
        ("holdout_checkpoint_lease_expire_001", "jobs.search"),
        ("holdout_checkpoint_duplicate_wakeup_001", "job_postings.import"),
        ("holdout_checkpoint_cancel_restore_001", "job_postings.import"),
        ("holdout_checkpoint_stale_worker_001", "jobs.search"),
    ],
)
def test_remediation_checkpoint_message_routes_declared_tool(
    case_id: str,
    expected_tool: str,
) -> None:
    case = _case(case_id, cases_path=REMEDIATION_CASES)
    planner = ScenarioPlanner(case, default_match_context())

    planned = asyncio.run(planner.plan(_request(case_id, cases_path=REMEDIATION_CASES)))

    assert planned.turn.kind is PlannerTurnKind.TOOL_CALLS
    assert planned.turn.tool_calls[0].tool_name == expected_tool


def test_specialized_capabilities_require_both_driver_acknowledgements() -> None:
    case = _case("live_tool_timeout_001")

    disabled = potential_driver_capabilities(
        case,
        options=DriverOptions(),
        network_enabled=False,
    )
    enabled = potential_driver_capabilities(
        case,
        options=DriverOptions(
            enable_specialized_drivers=True,
            exclusive_agent_worker=True,
        ),
        network_enabled=False,
    )

    assert "fault.tool_timeout" not in disabled
    assert "fault.tool_timeout" in enabled


def test_specialized_capabilities_do_not_bypass_external_prerequisites() -> None:
    options = DriverOptions(
        enable_specialized_drivers=True,
        exclusive_agent_worker=True,
    )
    network_case = _case("live_selection_web_search_001")
    fixture_case = _case("live_approval_matching_pending_001")

    network_disabled = potential_driver_capabilities(
        network_case,
        options=options,
        network_enabled=False,
    )
    fixture_unverified = potential_driver_capabilities(
        fixture_case,
        options=options,
        network_enabled=False,
    )

    assert "network.public_search" not in network_disabled
    assert "fixture.matching_pair" not in fixture_unverified


def test_corrupt_succeeded_receipt_maps_to_failed_integrity_observation() -> None:
    invocation = SimpleNamespace(
        call_id="call_1",
        tool_name="job_postings.import",
        tool_version="1",
        input_digest="a" * 64,
    )
    receipt = SimpleNamespace(
        status="succeeded",
        output={"tampered": True},
        output_digest="0" * 64,
    )

    with pytest.raises(AgentToolReceiptOutputIntegrityError):
        _receipt_observation(invocation, receipt)

    observation = _invalid_receipt_output_observation(invocation)
    assert observation.status is ObservationStatus.FAILED
    assert observation.error_code == "TOOL_OUTPUT_INVALID"


@pytest.mark.parametrize("sqlstate", ["40001", "40P01"])
def test_benchmark_decision_retries_only_transaction_conflicts(sqlstate: str) -> None:
    original = SimpleNamespace(sqlstate=sqlstate)
    error = OperationalError("decision", {}, original)

    assert _is_retryable_transaction_error(error) is True


def test_benchmark_decision_does_not_retry_other_database_errors() -> None:
    original = SimpleNamespace(sqlstate="23505")
    error = OperationalError("decision", {}, original)

    assert _is_retryable_transaction_error(error) is False
