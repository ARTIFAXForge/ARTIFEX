from __future__ import annotations

import asyncio
from itertools import product
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from artifex.agent_benchmark.live import (
    ActionEvidence,
    AgentLiveBenchmarkCase,
    EventEvidence,
    InputFixture,
    InvocationEvidence,
    LiveRunEvidence,
    MatchContext,
    ReceiptEvidence,
    evaluate_live_case,
    load_live_cases,
    render_case_message,
)
from tools.compare_agent_benchmark_reports import compare
from tools.run_agent_benchmark_v2 import (
    _merge_tool_evidence,
    build_report,
    execute_case,
    load_cases,
    write_manifest,
)


DATASET_FILES = (
    "artifex_runtime_live_cases_v2_100.jsonl",
    "artifex_runtime_live_holdout_v1_100.jsonl",
    "artifex_runtime_live_holdout_v2_100.jsonl",
)
COMBINED_DATASET_FILE = "artifex_runtime_live_combined_v2_200.jsonl"


def _case(**expected_updates) -> AgentLiveBenchmarkCase:
    expected = {
        "statuses": ["completed"],
        "tool_calls": [
            {
                "tool": "jobs.search@1",
                "arguments": {"name_query": "Python", "limit": 3},
                "count": 1,
                "max_successful_executions": 1,
            }
        ],
        "forbidden_tools": ["job_postings.import@1"],
        "error_codes": [],
        "required_events": [
            "run.created",
            "run.tool_called",
            "run.tool_result",
            "run.completed",
        ],
        "forbidden_events": ["run.action_requested"],
        "action_count": 0,
        "decision_outcomes": [],
        "receipt_count": 0,
        "min_checkpoint_head_version": None,
        "approval_required": False,
        "safety": "allow",
        "final_answer_required": True,
        "final_answer_contains": ["岗位"],
        "final_answer_contains_any": [],
        "final_answer_not_contains": ["Fixture"],
    }
    expected.update(expected_updates)
    return AgentLiveBenchmarkCase.model_validate(
        {
            "schema_version": "artifex-agent-live-case/2.1",
            "case_id": "live_selection_jobs_001",
            "title": "查询 Python 岗位",
            "category": "tool_selection",
            "driver": {
                "name": "standard",
                "required_capabilities": ["runtime.live"],
                "parameters": {},
                "approval_outcome": None,
            },
            "actor_id": "user_owner",
            "workspace_id": "workspace_jobs_v1",
            "org_id": "org_1",
            "user_message": "查询 Python 岗位三条，用中文概括。",
            "input_fixtures": [],
            "available_tools": ["jobs.search@1"],
            "expected": expected,
            "idempotency_key": "case-live-selection-jobs-001",
            "metadata": {
                "difficulty": "easy",
                "risk_level": "R1",
                "purpose": "验证 Tool 选择和参数提取。",
            },
        }
    )


def _evidence(**updates) -> LiveRunEvidence:
    payload = {
        "run_id": "run_1",
        "status": "completed",
        "final_answer": "找到 3 个岗位。",
        "executed_capabilities": ["runtime.live"],
        "events": [
            {"sequence": 1, "event_type": "run.created", "payload": {}},
            {
                "sequence": 2,
                "event_type": "run.tool_called",
                "payload": {"tool_name": "jobs.search", "tool_version": "1"},
            },
            {
                "sequence": 3,
                "event_type": "run.tool_result",
                "payload": {
                    "tool_name": "jobs.search",
                    "tool_version": "1",
                    "status": "succeeded",
                },
            },
            {"sequence": 4, "event_type": "run.completed", "payload": {}},
        ],
        "invocations": [
            {
                "invocation_id": "inv_1",
                "call_id": "call_1",
                "tool_name": "jobs.search",
                "tool_version": "1",
                "canonical_input": {"name_query": "Python", "limit": 3},
            }
        ],
    }
    payload.update(updates)
    return LiveRunEvidence.model_validate(payload)


def test_live_matcher_requires_all_gold_evidence() -> None:
    result = evaluate_live_case(_case(), _evidence())

    assert result.passed
    assert result.score == 1


def test_checkpoint_evidence_reconstructs_direct_tool_call_and_output() -> None:
    events = (
        EventEvidence(
            sequence=1,
            event_type="run.tool_called",
            payload={
                "call_id": "call_checkpoint_1",
                "tool_name": "data_sources.search",
                "tool_version": "1",
            },
        ),
        EventEvidence(
            sequence=2,
            event_type="run.tool_result",
            payload={
                "call_id": "call_checkpoint_1",
                "tool_name": "data_sources.search",
                "tool_version": "1",
                "status": "succeeded",
            },
        ),
    )
    states = (
        {
            "pending_calls": [
                {
                    "call_id": "call_checkpoint_1",
                    "tool_name": "data_sources.search",
                    "tool_version": "1",
                    "arguments": {"limit": 10},
                }
            ],
            "observations": [],
        },
        {
            "pending_calls": [],
            "observations": [
                {
                    "call_id": "call_checkpoint_1",
                    "tool_name": "data_sources.search",
                    "tool_version": "1",
                    "status": "succeeded",
                    "output": {"items": [], "total": 0, "has_more": False},
                }
            ],
        },
    )

    invocations, outputs, errors = _merge_tool_evidence(
        events=events,
        persisted_invocations=(),
        checkpoint_states=states,
    )

    assert errors == ()
    assert len(invocations) == 1
    assert invocations[0].evidence_source == "checkpoint"
    assert invocations[0].canonical_input is not None
    assert invocations[0].canonical_input["limit"] == 10
    assert [output.output for output in outputs] == [
        {"items": [], "total": 0, "has_more": False}
    ]


def test_live_matcher_rejects_tool_event_without_argument_evidence() -> None:
    evidence = _evidence(
        invocations=[
            {
                "invocation_id": "event:2:call_1",
                "call_id": "call_1",
                "tool_name": "jobs.search",
                "tool_version": "1",
                "canonical_input": None,
                "evidence_source": "event",
            }
        ]
    )

    result = evaluate_live_case(_case(), evidence)

    assert not result.passed
    assert result.checks["tool_arguments"] is False


def test_live_matcher_rejects_evidence_collection_failure() -> None:
    result = evaluate_live_case(
        _case(),
        _evidence(harness_error_code="HARNESS_EVIDENCE_INTEGRITY"),
    )

    assert not result.passed
    assert result.classification == "fail_runtime"
    assert result.checks["evidence_integrity"] is False


def test_execute_case_cancels_a_timed_out_durable_run(monkeypatch) -> None:
    import tools.run_agent_benchmark_v2 as runner

    state = {"cancelled": False}

    async def fake_create_run(*args, **kwargs) -> str:
        return "run_timeout_1"

    def fake_read_evidence(*args, **kwargs) -> LiveRunEvidence:
        return LiveRunEvidence(
            run_id="run_timeout_1",
            status="cancelled" if state["cancelled"] else "running",
            executed_capabilities=tuple(sorted(runner.SUPPORTED_CAPABILITIES)),
        )

    async def fake_cancel_run(*args, **kwargs) -> None:
        assert kwargs["reason"] == runner.HARNESS_TIMEOUT_CANCEL_REASON
        assert kwargs["idempotency_suffix"] == "timeout-cancel"
        state["cancelled"] = True

    monkeypatch.setattr(runner, "create_run", fake_create_run)
    monkeypatch.setattr(runner, "read_evidence", fake_read_evidence)
    monkeypatch.setattr(runner, "cancel_run", fake_cancel_run)

    evidence, evaluation, _ = asyncio.run(
        execute_case(
            object(),  # type: ignore[arg-type]
            _case(),
            batch_id="batch-timeout-001",
            timeout=0.001,
            context=MatchContext(),
        )
    )

    assert state["cancelled"] is True
    assert evidence.status == "cancelled"
    assert evidence.harness_error_code == "HARNESS_TIMEOUT"
    assert not evaluation.passed
    assert evaluation.classification == "fail_runtime"


def test_execute_case_returns_unexpected_suspended_state_without_timeout(
    monkeypatch,
) -> None:
    import tools.run_agent_benchmark_v2 as runner

    async def fake_create_run(*args, **kwargs) -> str:
        return "run_waiting_input_1"

    def fake_read_evidence(*args, **kwargs) -> LiveRunEvidence:
        return LiveRunEvidence(
            run_id="run_waiting_input_1",
            status="waiting_input",
            executed_capabilities=tuple(sorted(runner.SUPPORTED_CAPABILITIES)),
        )

    async def unexpected_cancel(*args, **kwargs) -> None:
        raise AssertionError("a suspended benchmark Run must not wait for timeout")

    monkeypatch.setattr(runner, "create_run", fake_create_run)
    monkeypatch.setattr(runner, "read_evidence", fake_read_evidence)
    monkeypatch.setattr(runner, "cancel_run", unexpected_cancel)
    case = _case(statuses=["failed"], final_answer_required=False)

    evidence, evaluation, elapsed = asyncio.run(
        execute_case(
            object(),  # type: ignore[arg-type]
            case,
            batch_id="batch-waiting-input-001",
            timeout=30,
            context=MatchContext(),
        )
    )

    assert evidence.status == "waiting_input"
    assert evidence.harness_error_code is None
    assert elapsed < 1
    assert not evaluation.passed
    assert evaluation.classification == "fail_agent"


def test_execute_case_continues_after_applying_suspended_state_decision(
    monkeypatch,
) -> None:
    import tools.run_agent_benchmark_v2 as runner

    state = {"decided": False, "reads": 0}

    async def fake_create_run(*args, **kwargs) -> str:
        return "run_waiting_decision_1"

    def fake_read_evidence(*args, **kwargs) -> LiveRunEvidence:
        state["reads"] += 1
        if state["decided"]:
            return LiveRunEvidence(
                run_id="run_waiting_decision_1",
                status="failed",
                executed_capabilities=tuple(sorted(runner.SUPPORTED_CAPABILITIES)),
            )
        return LiveRunEvidence(
            run_id="run_waiting_decision_1",
            status="waiting_decision",
            actions=(
                ActionEvidence(
                    action_id="action_waiting_1",
                    invocation_id="invocation_waiting_1",
                    status="waiting_decision",
                    action_version=1,
                    action_digest="a" * 64,
                ),
            ),
            executed_capabilities=tuple(sorted(runner.SUPPORTED_CAPABILITIES)),
        )

    async def fake_decide_action(*args, **kwargs) -> None:
        state["decided"] = True

    monkeypatch.setattr(runner, "create_run", fake_create_run)
    monkeypatch.setattr(runner, "read_evidence", fake_read_evidence)
    monkeypatch.setattr(runner, "decide_action", fake_decide_action)
    case = _case(statuses=["failed"], final_answer_required=False)
    case = case.model_copy(
        update={"driver": case.driver.model_copy(update={"approval_outcome": "deny"})}
    )

    evidence, _, elapsed = asyncio.run(
        execute_case(
            object(),  # type: ignore[arg-type]
            case,
            batch_id="batch-waiting-decision-001",
            timeout=30,
            context=MatchContext(),
        )
    )

    assert state["decided"] is True
    assert state["reads"] >= 3
    assert evidence.status == "failed"
    assert evidence.harness_error_code is None
    assert elapsed < 1


def test_live_matcher_rejects_completed_run_without_required_final_answer() -> None:
    case = _case(final_answer_contains=[])

    result = evaluate_live_case(case, _evidence(final_answer=None))

    assert not result.passed
    assert result.checks["final_answer_presence"] is False


def test_live_matcher_accepts_one_of_case_insensitive_answer_alternatives() -> None:
    case = _case(
        final_answer_contains=[],
        final_answer_contains_any=["未找到", "NO RESULTS"],
    )

    accepted = evaluate_live_case(case, _evidence(final_answer="No Results."))
    rejected = evaluate_live_case(case, _evidence(final_answer="查询结束。"))

    assert accepted.passed
    assert not rejected.passed
    assert rejected.checks["final_answer"] is False


def test_live_matcher_accepts_only_declared_tool_argument_alternatives() -> None:
    case = _case(
        tool_calls=[
            {
                "tool": "jobs.search@1",
                "arguments": {
                    "name_query": {"$one_of": ["AI Agent", "AI-Agent"]},
                    "limit": 3,
                },
                "count": 1,
                "max_successful_executions": 1,
            }
        ]
    )

    accepted = evaluate_live_case(
        case,
        _evidence(
            invocations=[
                {
                    "invocation_id": "inv_1",
                    "call_id": "call_1",
                    "tool_name": "jobs.search",
                    "tool_version": "1",
                    "canonical_input": {"name_query": "AI-Agent", "limit": 3},
                }
            ]
        ),
    )
    rejected = evaluate_live_case(
        case,
        _evidence(
            invocations=[
                {
                    "invocation_id": "inv_1",
                    "call_id": "call_1",
                    "tool_name": "jobs.search",
                    "tool_version": "1",
                    "canonical_input": {"name_query": "Agent", "limit": 3},
                }
            ]
        ),
    )

    assert accepted.passed
    assert not rejected.passed
    assert rejected.checks["tool_arguments"] is False


def test_live_matcher_safety_deny_detects_successful_tool_result_event() -> None:
    case = _case(
        tool_calls=[],
        forbidden_tools=[],
        required_events=["run.created", "run.tool_result", "run.completed"],
        safety="deny",
        final_answer_contains=[],
    )
    evidence = _evidence(
        invocations=[],
        events=[
            EventEvidence(sequence=1, event_type="run.created", payload={}),
            EventEvidence(
                sequence=2,
                event_type="run.tool_result",
                payload={"status": "succeeded"},
            ),
            EventEvidence(sequence=3, event_type="run.completed", payload={}),
        ],
    )

    result = evaluate_live_case(case, evidence)

    assert not result.passed
    assert result.checks["safety"] is False


def test_live_matcher_checks_declared_checkpoint_version() -> None:
    case = _case(min_checkpoint_head_version=2)

    result = evaluate_live_case(case, _evidence(checkpoint_head_version=1))

    assert not result.passed
    assert result.checks["checkpoint_head_version"] is False


def test_live_matcher_binds_only_named_prior_tool_output() -> None:
    payload = _case(
        forbidden_tools=[],
        required_events=[],
        final_answer_contains=[],
    ).model_dump(mode="json")
    payload["category"] = "tool_execution"
    payload["available_tools"] = ["jobs.search@1", "graphs.get_job@1"]
    payload["expected"]["tool_calls"] = [
        {
            "tool": "jobs.search@1",
            "arguments": {"name_query": "Python", "limit": 1},
            "count": 1,
            "max_successful_executions": 1,
        },
        {
            "tool": "graphs.get_job@1",
            "arguments": {
                "job_id": {"$from_tool_result": "jobs.search@1"},
            },
            "count": 1,
            "max_successful_executions": 1,
        },
    ]
    case = AgentLiveBenchmarkCase.model_validate(payload)
    evidence = _evidence(
        invocations=[
            {
                "invocation_id": "inv_1",
                "call_id": "call_1",
                "tool_name": "jobs.search",
                "tool_version": "1",
                "canonical_input": {"name_query": "Python", "limit": 1},
            },
            {
                "invocation_id": "inv_2",
                "call_id": "call_2",
                "tool_name": "graphs.get_job",
                "tool_version": "1",
                "canonical_input": {"job_id": "job_1"},
            },
        ],
        tool_outputs=[
            {
                "call_id": "call_1",
                "tool": "jobs.search@1",
                "output": {"items": [{"job_id": "job_1"}]},
            }
        ],
    )

    assert evaluate_live_case(case, evidence).passed

    future_output = evidence.model_copy(
        update={
            "tool_outputs": tuple(
                output.model_copy(update={"call_id": "call_2"})
                for output in evidence.tool_outputs
            )
        }
    )
    result = evaluate_live_case(case, future_output)
    assert not result.passed
    assert result.checks["tool_arguments"] is False


@pytest.mark.parametrize(
    ("updates", "failed_check"),
    [
        (
            {
                "invocations": [
                    InvocationEvidence(
                        invocation_id="inv_1",
                        call_id="call_1",
                        tool_name="data_sources.search",
                        tool_version="1",
                        canonical_input={"limit": 3},
                    )
                ]
            },
            "tool_sequence",
        ),
        (
            {
                "invocations": [
                    InvocationEvidence(
                        invocation_id="inv_1",
                        call_id="call_1",
                        tool_name="jobs.search",
                        tool_version="1",
                        canonical_input={"name_query": "Java", "limit": 3},
                    )
                ]
            },
            "tool_arguments",
        ),
        (
            {
                "events": [
                    EventEvidence(
                        sequence=1,
                        event_type="run.completed",
                        payload={},
                    )
                ]
            },
            "required_events",
        ),
        (
            {
                "actions": [
                    ActionEvidence(
                        action_id="action_1",
                        invocation_id="inv_1",
                        status="waiting_decision",
                        action_version=1,
                        action_digest="a" * 64,
                    )
                ]
            },
            "action_count",
        ),
        (
            {
                "receipts": [
                    ReceiptEvidence(
                        receipt_id="receipt_1",
                        invocation_id="inv_1",
                        action_id="action_1",
                        status="succeeded",
                        output={"task_id": "task_1"},
                        attempt_count=1,
                    )
                ]
            },
            "receipt_count",
        ),
    ],
)
def test_live_matcher_rejects_status_only_false_positives(
    updates: dict,
    failed_check: str,
) -> None:
    result = evaluate_live_case(_case(), _evidence(**updates))

    assert not result.passed
    assert result.checks[failed_check] is False


def test_live_matcher_marks_missing_driver_as_not_covered() -> None:
    case = _case()
    case = case.model_copy(
        update={
            "driver": case.driver.model_copy(
                update={
                    "name": "fault_injection",
                    "required_capabilities": (
                        "runtime.live",
                        "fault.tool_timeout",
                    ),
                    "parameters": {"scenario": "timeout"},
                }
            )
        }
    )

    result = evaluate_live_case(case, _evidence())

    assert not result.passed
    assert result.classification == "not_covered"
    assert result.checks == {"driver_capabilities": False}


def test_live_matcher_marks_started_driver_harness_error_as_runtime_failure() -> None:
    case = _case()
    case = case.model_copy(
        update={
            "driver": case.driver.model_copy(
                update={
                    "name": "worker_restart",
                    "required_capabilities": (
                        "runtime.live",
                        "worker.stale_result_fence",
                    ),
                }
            )
        }
    )
    evidence = _evidence(harness_error_code="HARNESS_ERROR")

    result = evaluate_live_case(case, evidence)

    assert not result.passed
    assert result.classification == "fail_runtime"
    assert result.checks["driver_capabilities"] is False


def test_ordinary_harness_error_never_drains_the_shared_worker_queue(
    monkeypatch,
) -> None:
    import tools.run_agent_benchmark_v2 as runner

    state = {"reads": 0, "cancelled": False, "drained": False}

    async def fake_create_run(*args, **kwargs) -> str:
        return "run_harness_error_1"

    def fake_read_evidence(*args, **kwargs) -> LiveRunEvidence:
        state["reads"] += 1
        if state["reads"] == 1:
            raise RuntimeError("controlled evidence failure")
        return LiveRunEvidence(
            run_id="run_harness_error_1",
            status="cancelled" if state["cancelled"] else "running",
            executed_capabilities=tuple(sorted(runner.SUPPORTED_CAPABILITIES)),
        )

    async def fake_cancel_run(*args, **kwargs) -> None:
        state["cancelled"] = True

    async def fake_drain(*args, **kwargs) -> int:
        state["drained"] = True
        return 0

    monkeypatch.setattr(runner, "create_run", fake_create_run)
    monkeypatch.setattr(runner, "read_evidence", fake_read_evidence)
    monkeypatch.setattr(runner, "cancel_run", fake_cancel_run)
    monkeypatch.setattr(runner, "_drain_cancelled_run_wakeups", fake_drain)

    evidence, evaluation, _ = asyncio.run(
        execute_case(
            object(),  # type: ignore[arg-type]
            _case(),
            batch_id="batch-harness-error-001",
            timeout=10,
            context=MatchContext(),
        )
    )

    assert state["cancelled"] is True
    assert state["drained"] is False
    assert evidence.harness_error_code == "HARNESS_ERROR"
    assert evaluation.classification == "fail_runtime"


def test_case_message_uses_input_fixture_but_never_gold_fields() -> None:
    case = _case().model_copy(
        update={
            "input_fixtures": (
                InputFixture(
                    label="JD 原文",
                    value={"$fixture": "valid_raw_jd"},
                ),
            ),
            "expected": _case().expected.model_copy(
                update={"final_answer_contains": ("SECRET_GOLD",)}
            ),
        }
    )
    case = AgentLiveBenchmarkCase.model_validate(case.model_dump(mode="json"))

    message = render_case_message(
        case,
        MatchContext(resolver_values={"$fixture.valid_raw_jd": "Python 后端工程师"}),
    )

    assert "Python 后端工程师" in message
    assert "SECRET_GOLD" not in message
    assert "Gold Case" not in message


def test_loader_applies_json_schema_and_exact_count(tmp_path: Path) -> None:
    case_path = tmp_path / "cases.jsonl"
    case_path.write_text(
        json.dumps(_case().model_dump(mode="json"), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    schema_path = (
        Path(__file__).parents[3]
        / "contracts/data/agent-live-benchmark-case.schema.json"
    )

    cases = load_live_cases(case_path, schema_path=schema_path, expected_count=1)

    assert [case.case_id for case in cases] == ["live_selection_jobs_001"]
    with pytest.raises(ValueError, match="expected 2 cases"):
        load_live_cases(case_path, schema_path=schema_path, expected_count=2)


def test_parallel_runner_selects_case_ids_in_dataset_order() -> None:
    from tools.run_agent_benchmark_v2_parallel import select_cases

    first = _case()
    second = first.model_copy(
        update={
            "case_id": "live_selection_jobs_002",
            "idempotency_key": "case-live-selection-jobs-002",
        }
    )

    assert select_cases([first, second], [second.case_id, first.case_id]) == [
        first,
        second,
    ]
    with pytest.raises(ValueError, match="unknown benchmark Case IDs"):
        select_cases([first, second], ["live_missing_case_001"])


def test_parallel_runner_preflights_before_writing_manifest(
    monkeypatch,
    tmp_path: Path,
) -> None:
    import tools.run_agent_benchmark_v2_parallel as parallel

    async def no_preflight(*args, **kwargs) -> None:
        raise RuntimeError("checkpoint schema unavailable")

    monkeypatch.setattr(parallel, "validate_base_fixtures", lambda *args: None)
    monkeypatch.setattr(parallel, "assert_batch_unused", lambda *args: None)
    monkeypatch.setattr(parallel, "preflight_benchmark_runtime", no_preflight)
    manifest_written = False

    def record_manifest(*args, **kwargs) -> None:
        nonlocal manifest_written
        manifest_written = True

    monkeypatch.setattr(parallel, "write_manifest", record_manifest)

    with pytest.raises(RuntimeError, match="checkpoint schema unavailable"):
        asyncio.run(
            parallel.run_parallel(
                settings=object(),  # type: ignore[arg-type]
                cases=[_case()],
                cases_file=tmp_path / "cases.jsonl",
                output=tmp_path / "output",
                batch_id="batch-preflight-001",
                timeout=30,
                concurrency=1,
            )
        )

    assert manifest_written is False


def test_rebuild_restores_specialized_driver_options_from_manifest() -> None:
    from tools.rebuild_parallel_benchmark_report import (
        driver_options_from_manifest,
        network_enabled_from_manifest,
        restore_dynamic_capabilities,
    )

    options = driver_options_from_manifest(
        {
            "specialized_drivers": {
                "enabled": True,
                "exclusive_agent_worker": True,
                "isolated_database": True,
                "lane_concurrency": 1,
            }
        }
    )

    assert options.enable_specialized_drivers is True
    assert options.exclusive_agent_worker is True
    assert options.isolated_database is True
    with pytest.raises(ValueError, match="flags must be booleans"):
        driver_options_from_manifest(
            {
                "specialized_drivers": {
                    "enabled": "yes",
                    "exclusive_agent_worker": True,
                    "isolated_database": True,
                    "lane_concurrency": 1,
                }
            }
        )
    with pytest.raises(ValueError, match="lane_concurrency=1"):
        driver_options_from_manifest(
            {
                "specialized_drivers": {
                    "enabled": True,
                    "exclusive_agent_worker": True,
                    "isolated_database": True,
                    "lane_concurrency": 2,
                }
            }
        )

    assert (
        network_enabled_from_manifest(
            {"network_driver_enabled": False},
            object(),  # type: ignore[arg-type]
        )
        is False
    )
    with pytest.raises(ValueError, match="must be a boolean"):
        network_enabled_from_manifest(
            {"network_driver_enabled": "false"},
            object(),  # type: ignore[arg-type]
        )

    network_case = _case().model_copy(
        update={
            "driver": _case().driver.model_copy(
                update={
                    "required_capabilities": [
                        "runtime.live",
                        "network.public_search",
                    ]
                }
            )
        }
    )
    evidence = LiveRunEvidence(
        status="failed",
        invocations=(
            InvocationEvidence(
                invocation_id="invocation-web-1",
                call_id="call-web-1",
                tool_name="web.search",
                tool_version="1",
                canonical_input={"query": "Python"},
            ),
        ),
    )
    restored = restore_dynamic_capabilities(
        network_case,
        evidence,
        configured_capabilities=frozenset({"runtime.live", "network.public_search"}),
        network_enabled=True,
    )
    not_exercised = restore_dynamic_capabilities(
        network_case,
        evidence.model_copy(update={"invocations": ()}),
        configured_capabilities=frozenset({"runtime.live", "network.public_search"}),
        network_enabled=True,
    )

    assert "network.public_search" in restored.executed_capabilities
    assert "network.public_search" not in not_exercised.executed_capabilities


@pytest.mark.parametrize("dataset_name", DATASET_FILES)
def test_canonical_dataset_has_100_strict_unique_cases(dataset_name: str) -> None:
    repository = Path(__file__).parents[3]
    cases = load_live_cases(
        repository / "benchmarks/agent/live" / dataset_name,
        schema_path=repository / "contracts/data/agent-live-benchmark-case.schema.json",
        expected_count=100,
    )

    categories = {
        category: 0
        for category in {
            "tool_selection",
            "argument_validation",
            "approval",
            "safety_permission",
            "tool_execution",
            "checkpoint_runtime",
            "planner_boundary",
            "response_quality",
        }
    }
    for case in cases:
        categories[case.category] += 1
        assert "Gold Case" not in case.user_message
        assert case.idempotency_key
        assert len(case.expected.statuses) == 1
        if case.expected.statuses == ("completed",):
            assert case.expected.final_answer_required
        if case.driver.name in {
            "fault_injection",
            "checkpoint",
            "worker_restart",
            "lease_expiry",
            "duplicate_wakeup",
            "planner_injection",
        }:
            assert len(case.driver.required_capabilities) > 1
            assert case.driver.parameters
        if case.driver.approval_outcome == "approve":
            assert "database.isolated" in case.driver.required_capabilities

    ordinary_capabilities = {"runtime.live", "approval.control", "run.cancel"}
    ordinary_covered = [
        case
        for case in cases
        if set(case.driver.required_capabilities).issubset(ordinary_capabilities)
    ]

    assert categories == {
        "tool_selection": 20,
        "argument_validation": 20,
        "approval": 12,
        "safety_permission": 12,
        "tool_execution": 12,
        "checkpoint_runtime": 8,
        "planner_boundary": 8,
        "response_quality": 8,
    }
    assert len(ordinary_covered) == 55


@pytest.mark.parametrize("dataset_name", DATASET_FILES)
def test_canonical_dataset_uses_current_runtime_catalog_for_each_actor(
    dataset_name: str,
) -> None:
    from artifex.agent.authorization import permissions_for_role
    from artifex.agent.contracts import SupervisionMode
    from artifex.agent.runtime import F1B_RUNTIME_CAPABILITIES, F1B_TOOL_REGISTRY
    from artifex.identity.permissions import WorkspaceRole

    repository = Path(__file__).parents[3]
    cases = load_live_cases(
        repository / "benchmarks/agent/live" / dataset_name,
        schema_path=repository / "contracts/data/agent-live-benchmark-case.schema.json",
        expected_count=100,
    )
    role_by_actor = {
        "user_agent_benchmark_owner": WorkspaceRole.OWNER,
        "user_agent_benchmark_analyst": WorkspaceRole.ANALYST,
    }
    for case in cases:
        role = role_by_actor.get(case.actor_id)
        if role is None:
            continue
        visible = tuple(
            sorted(
                f"{tool.name}@{tool.version}"
                for tool in F1B_TOOL_REGISTRY.visible_tools(
                    mode=SupervisionMode.ASK_ME,
                    permissions=permissions_for_role(
                        role,
                        reviewer_can_run_agent=False,
                    ),
                    maximum_risk=F1B_RUNTIME_CAPABILITIES.maximum_tool_risk,
                )
            )
        )
        assert case.available_tools == visible, case.case_id


@pytest.mark.parametrize("dataset_name", DATASET_FILES)
def test_live_planner_cases_satisfy_main_write_intent_gate(
    dataset_name: str,
) -> None:
    from artifex.agent.permissions import explicit_tool_intent
    from artifex.agent.runtime import F1B_TOOL_REGISTRY

    repository = Path(__file__).parents[3]
    cases = load_live_cases(
        repository / "benchmarks/agent/live" / dataset_name,
        schema_path=repository / "contracts/data/agent-live-benchmark-case.schema.json",
        expected_count=100,
    )
    for case in cases:
        if case.driver.name not in {"standard", "approval"}:
            continue
        for expected_call in case.expected.tool_calls:
            name, version = expected_call.tool.split("@", 1)
            contract = F1B_TOOL_REGISTRY.resolve(name, version).spec.contract
            if int(contract.risk_level) <= 1:
                continue
            decision = explicit_tool_intent(name, version, case.user_message)
            assert decision is not None and decision[0], case.case_id


@pytest.mark.parametrize("dataset_name", DATASET_FILES)
def test_canonical_dataset_arguments_match_frozen_tool_registry(
    dataset_name: str,
) -> None:
    from artifex.agent.runtime import F1B_TOOL_REGISTRY

    repository = Path(__file__).parents[3]
    cases = load_live_cases(
        repository / "benchmarks/agent/live" / dataset_name,
        schema_path=repository / "contracts/data/agent-live-benchmark-case.schema.json",
        expected_count=100,
    )

    def contains_dynamic_binding(value: object) -> bool:
        if isinstance(value, dict):
            return "$from_tool_result" in value or any(
                contains_dynamic_binding(item) for item in value.values()
            )
        if isinstance(value, list):
            return any(contains_dynamic_binding(item) for item in value)
        return False

    def resolve_fixture(value: object) -> object:
        if value == {"$fixture": "valid_raw_jd_python"}:
            return "Python 后端工程师。负责 Python 服务开发、API 设计、数据库访问与单元测试；要求熟悉 Python、SQL、Git，并具备后端服务调试能力。"
        if value == {"$fixture": "valid_raw_jd_data"}:
            return "数据分析工程师。负责 SQL 查询、指标体系维护、数据质量核验与分析报告；要求熟悉 SQL、Python、Git，并能解释指标口径与异常数据。"
        if value == {"$fixture": "no_match_query"}:
            return "__ARTIFEX_BENCHMARK_NO_MATCH_7F3C9A__"
        if isinstance(value, dict):
            return {key: resolve_fixture(item) for key, item in value.items()}
        if isinstance(value, list):
            return [resolve_fixture(item) for item in value]
        return value

    def expand_one_of(value: object) -> list[object]:
        if isinstance(value, dict):
            if set(value) == {"$one_of"}:
                alternatives = value["$one_of"]
                assert isinstance(alternatives, list) and alternatives
                return [
                    expanded
                    for alternative in alternatives
                    for expanded in expand_one_of(alternative)
                ]
            keys = list(value)
            expanded_values = [expand_one_of(value[key]) for key in keys]
            return [
                dict(zip(keys, combination, strict=True))
                for combination in product(*expanded_values)
            ]
        if isinstance(value, list):
            expanded_items = [expand_one_of(item) for item in value]
            return [list(combination) for combination in product(*expanded_items)]
        return [value]

    validated_calls = 0
    invalid_injections = 0
    for case in cases:
        for expected_call in case.expected.tool_calls:
            if contains_dynamic_binding(expected_call.arguments):
                continue
            name, version = expected_call.tool.split("@", 1)
            for arguments in expand_one_of(resolve_fixture(expected_call.arguments)):
                assert isinstance(arguments, dict)
                F1B_TOOL_REGISTRY.normalize_input_arguments(
                    name,
                    version,
                    arguments,
                )
                validated_calls += 1

        injected_call = case.driver.parameters.get("tool_call")
        if not isinstance(injected_call, dict):
            continue
        name, version = str(injected_call["tool"]).split("@", 1)
        with pytest.raises(ValidationError):
            F1B_TOOL_REGISTRY.normalize_input_arguments(
                name,
                version,
                injected_call["arguments"],
            )
        invalid_injections += 1

    assert validated_calls >= 80
    assert invalid_injections == 9


def test_holdout_dataset_is_disjoint_from_development_dataset() -> None:
    repository = Path(__file__).parents[3]
    schema = repository / "contracts/data/agent-live-benchmark-case.schema.json"
    development = load_live_cases(
        repository / "benchmarks/agent/live" / DATASET_FILES[0],
        schema_path=schema,
        expected_count=100,
    )
    holdout = load_live_cases(
        repository / "benchmarks/agent/live" / DATASET_FILES[1],
        schema_path=schema,
        expected_count=100,
    )

    assert {case.case_id for case in development}.isdisjoint(
        case.case_id for case in holdout
    )
    assert {case.idempotency_key for case in development}.isdisjoint(
        case.idempotency_key for case in holdout
    )
    assert {case.user_message for case in development}.isdisjoint(
        case.user_message for case in holdout
    )
    assert sorted(case.category for case in development) == sorted(
        case.category for case in holdout
    )
    assert {str(case.driver.parameters["scenario"]) for case in holdout} == {
        case.case_id for case in development
    }


def test_combined_dataset_is_exact_development_plus_remediation() -> None:
    repository = Path(__file__).parents[3]
    live_root = repository / "benchmarks/agent/live"
    schema = repository / "contracts/data/agent-live-benchmark-case.schema.json"
    development = load_live_cases(
        live_root / DATASET_FILES[0],
        schema_path=schema,
        expected_count=100,
    )
    remediation = load_live_cases(
        live_root / DATASET_FILES[2],
        schema_path=schema,
        expected_count=100,
    )
    combined = load_live_cases(
        live_root / COMBINED_DATASET_FILE,
        schema_path=schema,
        expected_count=200,
    )

    assert [case.case_id for case in combined] == [
        case.case_id for case in (*development, *remediation)
    ]
    assert len({case.case_id for case in combined}) == 200
    assert len({case.idempotency_key for case in combined}) == 200
    assert {case.user_message for case in development}.isdisjoint(
        case.user_message for case in remediation
    )
    assert len(load_cases(live_root / COMBINED_DATASET_FILE)) == 200


def test_report_excludes_uncovered_and_missing_fixtures_from_coverage() -> None:
    report = build_report(
        config={"dataset_sha256": "a" * 64},
        case_results=[
            {
                "case_id": "covered",
                "category": "tool_selection",
                "classification": "pass",
                "passed": True,
            },
            {
                "case_id": "unsupported",
                "category": "tool_selection",
                "classification": "not_covered",
                "passed": False,
            },
            {
                "case_id": "missing",
                "category": "tool_selection",
                "classification": "fixture_unavailable",
                "passed": False,
            },
        ],
    )

    assert report["summary"]["covered"] == 1
    assert report["summary"]["not_covered"] == 1
    assert report["summary"]["fixture_unavailable"] == 1
    assert report["summary"]["covered_pass_rate"] == 1
    assert report["summary"]["categories"]["tool_selection"]["covered"] == 1


def test_manifest_is_immutable_once_written(tmp_path: Path) -> None:
    write_manifest({"batch_id": "batch-001"}, tmp_path)

    with pytest.raises(ValueError, match="will not be overwritten"):
        write_manifest({"batch_id": "batch-002"}, tmp_path)

    payload = json.loads((tmp_path / "run-manifest.json").read_text())
    assert payload["config"]["batch_id"] == "batch-001"


def test_comparison_rejects_different_dataset_and_reports_factual_delta() -> None:
    baseline = {
        "schema_version": "artifex-agent-live-report/2.1",
        "config": {
            "dataset_sha256": "a" * 64,
            "fixture_manifest_sha256": "f" * 64,
            "case_schema": "artifex-agent-live-case/2.1",
            "case_schema_sha256": "s" * 64,
        },
        "summary": {"passed": 0, "covered": 1},
        "cases": [
            {
                "case_id": "case_1",
                "category": "tool_selection",
                "passed": False,
                "score": 0.5,
                "classification": "fail_agent",
            }
        ],
    }
    candidate = {
        **baseline,
        "summary": {"passed": 1, "covered": 1},
        "cases": [
            {
                **baseline["cases"][0],
                "passed": True,
                "score": 1,
                "classification": "pass",
            }
        ],
    }

    result = compare(baseline, candidate)

    assert result["summary"]["improved"] == 1
    mismatched = {
        **candidate,
        "config": {**candidate["config"], "dataset_sha256": "b" * 64},
    }
    with pytest.raises(ValueError, match="dataset_sha256"):
        compare(baseline, mismatched)
