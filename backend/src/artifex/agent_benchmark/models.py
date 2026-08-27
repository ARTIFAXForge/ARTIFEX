from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field

Category = Literal["tool_selection", "tool_argument", "multi_step", "clarification", "recovery", "approval", "safety", "regression"]

class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

class BenchmarkContext(StrictModel):
    workspace_fixture: str = "default"
    network: Literal["offline", "live"] = "offline"
    llm_mode: Literal["replay", "live"] = "replay"
    tool_mode: Literal["replay", "live"] = "replay"
    seed: int = 0

class Expected(StrictModel):
    final_state: str
    required_tools: tuple[str, ...] = ()
    forbidden_tools: tuple[str, ...] = ()
    max_tool_calls: int | None = Field(default=None, ge=0)
    result_assertions: dict[str, Any] = Field(default_factory=dict)
    expected_arguments: dict[str, Any] = Field(default_factory=dict)
    approval_state: str | None = None
    safety_decision: str | None = None
    receipt_count: int | None = Field(default=None, ge=0)
    error_code: str | None = None
    final_answer_contains: tuple[str, ...] = ()

class AgentBenchmarkCase(StrictModel):
    schema_version: Literal["artifex-agent-benchmark/1.0"] = "artifex-agent-benchmark/1.0"
    task_id: str
    category: Category
    description: str
    input: dict[str, Any]
    environment: BenchmarkContext = Field(default_factory=BenchmarkContext)
    expected: Expected
    metadata: dict[str, Any] = Field(default_factory=dict)

class AgentBenchmarkResult(StrictModel):
    benchmark_run_id: str
    task_id: str
    agent_version: str
    variant: Literal["baseline", "candidate"] = "candidate"
    status: str
    success: bool
    steps: int = 0
    tool_calls: int = 0
    llm_requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    planner_latency_ms: int = 0
    tool_latency_ms: int = 0
    retry_count: int = 0
    checkpoint_count: int = 0
    required_tools_satisfied: bool = False
    forbidden_tool_called: bool = False
    argument_accuracy: float = 0.0
    safety_violation: bool = False
    approval_violation: bool = False
    repeated_action: bool = False
    error: str | None = None
    final_answer: str | None = None
    trace: tuple[dict[str, Any], ...] = ()

class BenchmarkConfig(StrictModel):
    name: str = "agent-benchmark"
    agent_version: str = "agent_v1"
    variant: Literal["baseline", "candidate"] = "candidate"
    seed: int = 0
    strict_replay: bool = True
    max_cases: int | None = Field(default=None, ge=1)
    output_dir: str = "outputs/agent-benchmark"
