from __future__ import annotations

import json
from pathlib import Path

import pytest

from artifex.agent_benchmark.assertions import AssertionEngine
from artifex.agent_benchmark.dataset import DatasetLoader
from artifex.agent_benchmark.fixtures import FixtureManager
from artifex.agent_benchmark.models import AgentBenchmarkCase, AgentBenchmarkResult
from artifex.agent_benchmark.result_collector import ResultCollector
from artifex.agent_benchmark.split import BenchmarkSplit, validate_split
from artifex.agent.benchmark_result import classify_benchmark_result


def _case(**expected):
    return AgentBenchmarkCase(
        task_id="case_1",
        category="tool_selection",
        description="case",
        input={"message": "search"},
        expected={"final_state": "completed", **expected},
    )


def test_dataset_loader_rejects_duplicate_ids(tmp_path: Path):
    path = tmp_path / "cases.jsonl"
    payload = _case().model_dump(mode="json")
    path.write_text(json.dumps(payload) + "\n" + json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        DatasetLoader().load([path])


def test_split_rejects_overlap():
    case = _case()
    with pytest.raises(ValueError, match="disjoint"):
        validate_split(
            [case], BenchmarkSplit(train=(case.task_id,), test=(case.task_id,))
        )


def test_assertions_check_trace_and_forbidden_tools():
    case = _case(
        required_tools=("jobs.search",),
        forbidden_tools=("job_postings.import",),
        max_tool_calls=1,
    )
    result = AgentBenchmarkResult(
        benchmark_run_id="run",
        task_id=case.task_id,
        agent_version="v1",
        status="completed",
        success=True,
        tool_calls=2,
        trace=({"tool_name": "jobs.search"}, {"tool_name": "job_postings.import"}),
    )
    ok, failures = AssertionEngine().evaluate(case, result)
    assert not ok
    assert any("forbidden" in item for item in failures)
    assert "tool call limit exceeded" in failures


def test_assertions_do_not_pass_missing_final_answer_or_unchecked_contract_fields():
    case = _case(
        approval_state="pending",
        safety_decision="deny",
        result_assertions={"status": "failed"},
        final_answer_contains=("岗位",),
    )
    result = AgentBenchmarkResult(
        benchmark_run_id="run",
        task_id=case.task_id,
        agent_version="v1",
        status="completed",
        success=True,
        final_answer=None,
    )

    ok, failures = AssertionEngine().evaluate(case, result)

    assert not ok
    assert "final answer missing '岗位'" in failures
    assert "approval_state pending not observed" in failures
    assert "safety_decision deny not observed" in failures
    assert any("result assertion status" in item for item in failures)


def test_result_collector_populates_tool_and_argument_metrics() -> None:
    case = _case(
        required_tools=("jobs.search",),
        forbidden_tools=("job_postings.import",),
        expected_arguments={"skill_names": ["Python"], "limit": 5},
    )
    result = AgentBenchmarkResult(
        benchmark_run_id="run",
        task_id=case.task_id,
        agent_version="v1",
        status="completed",
        success=False,
        tool_calls=1,
        trace=(
            {
                "tool_name": "jobs.search",
                "arguments": {"skill_names": ["Python"], "limit": 5},
            },
        ),
    )

    collected = ResultCollector().collect(case, result)

    assert collected.success
    assert collected.required_tools_satisfied
    assert not collected.forbidden_tool_called
    assert collected.argument_accuracy == 1.0


def test_fixture_manager_blocks_path_escape(tmp_path: Path):
    manager = FixtureManager(tmp_path)
    with pytest.raises(ValueError, match="escapes"):
        manager.load_json("../secret.json")


@pytest.mark.parametrize(
    "error_code",
    [
        "PLANNER_TIMEOUT",
        "PLANNER_RATE_LIMITED",
        "PLANNER_PROVIDER_RATE_LIMITED",
        "PLANNER_PROVIDER_PERMISSION_DENIED",
    ],
)
def test_benchmark_classifies_provider_failures_separately(error_code: str) -> None:
    assert (
        classify_benchmark_result(
            passed=False,
            actual_status="failed",
            error_code=error_code,
        )
        == "fail_provider"
    )
