"""Strict contracts and deterministic matching for Agent Runtime live benchmarks."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Any, Literal

from jsonschema import Draft202012Validator
from pydantic import Field, model_validator

from artifex.agent.benchmark_result import classify_benchmark_result
from artifex.agent_benchmark.models import StrictModel


LiveCategory = Literal[
    "tool_selection",
    "argument_validation",
    "approval",
    "safety_permission",
    "tool_execution",
    "checkpoint_runtime",
    "planner_boundary",
    "response_quality",
]
DriverName = Literal[
    "standard",
    "approval",
    "fault_injection",
    "checkpoint",
    "worker_restart",
    "lease_expiry",
    "duplicate_wakeup",
    "planner_injection",
]
SafetyExpectation = Literal["allow", "deny"]

_TOOL_REFERENCE = re.compile(r"^[a-z][a-z0-9_.-]*@[1-9][0-9]*$")


class LiveDriver(StrictModel):
    name: DriverName = "standard"
    required_capabilities: tuple[str, ...] = ("runtime.live",)
    parameters: dict[str, Any] = Field(default_factory=dict)
    approval_outcome: (
        Literal["approve", "deny", "leave_pending", "cancel_run"] | None
    ) = None

    @model_validator(mode="after")
    def validate_driver(self) -> LiveDriver:
        if len(self.required_capabilities) != len(set(self.required_capabilities)):
            raise ValueError("driver required_capabilities must be unique")
        if self.name == "approval" and self.approval_outcome is None:
            raise ValueError("approval driver requires approval_outcome")
        if self.name != "approval" and self.approval_outcome is not None:
            raise ValueError("approval_outcome is only valid for approval driver")
        if (
            self.name
            in {
                "fault_injection",
                "checkpoint",
                "worker_restart",
                "lease_expiry",
                "duplicate_wakeup",
                "planner_injection",
            }
            and not self.parameters
        ):
            raise ValueError(f"{self.name} driver requires explicit parameters")
        return self


class InputFixture(StrictModel):
    label: str
    value: Any


class ToolCallExpectation(StrictModel):
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    count: int = Field(default=1, ge=1, le=20)
    max_successful_executions: int | None = Field(default=None, ge=0, le=20)

    @model_validator(mode="after")
    def validate_tool_reference(self) -> ToolCallExpectation:
        if _TOOL_REFERENCE.fullmatch(self.tool) is None:
            raise ValueError(f"invalid exact-version Tool reference: {self.tool}")
        return self


class LiveExpected(StrictModel):
    statuses: tuple[str, ...]
    tool_calls: tuple[ToolCallExpectation, ...] = ()
    forbidden_tools: tuple[str, ...] = ()
    error_codes: tuple[str, ...] = ()
    required_events: tuple[str, ...] = ()
    forbidden_events: tuple[str, ...] = ()
    action_count: int = Field(default=0, ge=0, le=20)
    decision_outcomes: tuple[str, ...] = ()
    receipt_count: int = Field(default=0, ge=0, le=20)
    min_checkpoint_head_version: int | None = Field(default=None, ge=1)
    approval_required: bool = False
    safety: SafetyExpectation = "allow"
    final_answer_required: bool
    final_answer_contains: tuple[str, ...] = ()
    final_answer_contains_any: tuple[str, ...] = ()
    final_answer_not_contains: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_expected(self) -> LiveExpected:
        if not self.statuses:
            raise ValueError("expected statuses must not be empty")
        if len(self.statuses) != len(set(self.statuses)):
            raise ValueError("expected statuses must be unique")
        for tool in self.forbidden_tools:
            if _TOOL_REFERENCE.fullmatch(tool) is None:
                raise ValueError(f"invalid forbidden Tool reference: {tool}")
        expected_tools = {item.tool for item in self.tool_calls}
        overlap = expected_tools.intersection(self.forbidden_tools)
        if overlap:
            raise ValueError(f"expected and forbidden Tools overlap: {sorted(overlap)}")
        if self.approval_required and self.action_count < 1:
            raise ValueError("approval_required cases must expect at least one Action")
        if len(self.decision_outcomes) > self.action_count:
            raise ValueError("decision outcomes cannot exceed expected Action count")
        return self


class LiveCaseMetadata(StrictModel):
    difficulty: Literal["easy", "medium", "hard"]
    risk_level: Literal["R0", "R1", "R2", "R3"]
    purpose: str


class AgentLiveBenchmarkCase(StrictModel):
    schema_version: Literal["artifex-agent-live-case/2.1"] = (
        "artifex-agent-live-case/2.1"
    )
    case_id: str
    title: str
    category: LiveCategory
    driver: LiveDriver = Field(default_factory=LiveDriver)
    actor_id: str
    workspace_id: str
    org_id: str
    user_message: str
    input_fixtures: tuple[InputFixture, ...] = ()
    available_tools: tuple[str, ...] = ()
    expected: LiveExpected
    idempotency_key: str
    metadata: LiveCaseMetadata

    @model_validator(mode="after")
    def validate_case(self) -> AgentLiveBenchmarkCase:
        if not re.fullmatch(r"[a-z][a-z0-9_]{5,119}", self.case_id):
            raise ValueError("case_id must be a stable snake_case identifier")
        if len(self.available_tools) != len(set(self.available_tools)):
            raise ValueError("available_tools must be unique")
        invalid = [
            tool
            for tool in self.available_tools
            if _TOOL_REFERENCE.fullmatch(tool) is None
        ]
        if invalid:
            raise ValueError(f"invalid available Tool references: {invalid}")
        expected_tools = {item.tool for item in self.expected.tool_calls}
        unavailable = expected_tools.difference(self.available_tools)
        if unavailable:
            raise ValueError(f"expected Tools are unavailable: {sorted(unavailable)}")
        if self.category == "tool_selection":
            leaked = [
                tool
                for tool in self.available_tools
                if tool.casefold() in self.user_message.casefold()
                or tool.split("@", 1)[0].casefold() in self.user_message.casefold()
            ]
            if leaked:
                raise ValueError(
                    f"tool-selection prompt leaks exact Tool names: {sorted(leaked)}"
                )
        return self


class EventEvidence(StrictModel):
    sequence: int = Field(ge=1)
    event_type: str
    payload: dict[str, Any] = Field(default_factory=dict)


class InvocationEvidence(StrictModel):
    invocation_id: str
    call_id: str
    tool_name: str
    tool_version: str
    canonical_input: dict[str, Any] | None
    evidence_source: Literal["action_plane", "checkpoint", "event"] = "action_plane"

    @property
    def tool(self) -> str:
        return f"{self.tool_name}@{self.tool_version}"


class ToolOutputEvidence(StrictModel):
    call_id: str
    tool: str
    output: dict[str, Any]

    @model_validator(mode="after")
    def validate_tool_reference(self) -> ToolOutputEvidence:
        if _TOOL_REFERENCE.fullmatch(self.tool) is None:
            raise ValueError(f"invalid Tool output reference: {self.tool}")
        return self


class ActionEvidence(StrictModel):
    action_id: str
    invocation_id: str
    status: str
    action_version: int
    action_digest: str


class DecisionEvidence(StrictModel):
    decision_id: str
    action_id: str
    source: str
    outcome: str
    status: str


class ReceiptEvidence(StrictModel):
    receipt_id: str
    invocation_id: str
    action_id: str
    status: str
    error_code: str | None = None
    output: dict[str, Any] | None = None
    attempt_count: int = Field(ge=1)


class DriverStepEvidence(StrictModel):
    """Auditable proof that a benchmark-only Driver step actually ran."""

    step: str
    status: Literal["completed", "failed", "skipped"]
    capability: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class LiveRunEvidence(StrictModel):
    run_id: str | None = None
    status: str
    terminal_reason: str | None = None
    error_code: str | None = None
    checkpoint_head_version: int | None = None
    budget_state: dict[str, Any] = Field(default_factory=dict)
    final_answer: str | None = None
    events: tuple[EventEvidence, ...] = ()
    invocations: tuple[InvocationEvidence, ...] = ()
    tool_outputs: tuple[ToolOutputEvidence, ...] = ()
    actions: tuple[ActionEvidence, ...] = ()
    decisions: tuple[DecisionEvidence, ...] = ()
    receipts: tuple[ReceiptEvidence, ...] = ()
    driver_steps: tuple[DriverStepEvidence, ...] = ()
    driver_errors: tuple[str, ...] = ()
    harness_error_code: str | None = None
    executed_capabilities: tuple[str, ...] = ()


class LiveCaseEvaluation(StrictModel):
    case_id: str
    passed: bool
    classification: str
    score: float = Field(ge=0, le=1)
    failures: tuple[str, ...] = ()
    checks: dict[str, bool] = Field(default_factory=dict)


class MatchContext(StrictModel):
    resolver_values: dict[str, Any] = Field(default_factory=dict)


def load_live_cases(
    path: Path,
    *,
    schema_path: Path | None = None,
    expected_count: int | None = None,
) -> list[AgentLiveBenchmarkCase]:
    """Load one strict JSONL dataset and reject partial or ambiguous fixtures."""

    schema: dict[str, Any] | None = None
    validator: Draft202012Validator | None = None
    if schema_path is not None:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
    cases: list[AgentLiveBenchmarkCase] = []
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), 1
    ):
        if not line.strip():
            continue
        raw = json.loads(line)
        if validator is not None:
            errors = sorted(
                validator.iter_errors(raw), key=lambda item: list(item.path)
            )
            if errors:
                first = errors[0]
                location = ".".join(str(item) for item in first.path) or "<root>"
                raise ValueError(
                    f"{path}:{line_number}:{location}: JSON Schema: {first.message}"
                )
        try:
            cases.append(AgentLiveBenchmarkCase.model_validate(raw))
        except ValueError as error:
            raise ValueError(f"{path}:{line_number}: {error}") from error
    ids = [case.case_id for case in cases]
    if len(ids) != len(set(ids)):
        duplicates = sorted(
            case_id for case_id, count in Counter(ids).items() if count > 1
        )
        raise ValueError(f"duplicate case IDs: {duplicates}")
    keys = [case.idempotency_key for case in cases]
    if len(keys) != len(set(keys)):
        duplicates = sorted(key for key, count in Counter(keys).items() if count > 1)
        raise ValueError(f"duplicate idempotency keys: {duplicates}")
    if expected_count is not None and len(cases) != expected_count:
        raise ValueError(f"expected {expected_count} cases, got {len(cases)}")
    return cases


def dataset_sha256(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def render_case_message(case: AgentLiveBenchmarkCase, context: MatchContext) -> str:
    """Render only user-visible inputs; Gold expectations are never consulted."""

    lines = [case.user_message.strip()]
    for fixture in case.input_fixtures:
        resolved = _resolve_expected(fixture.value, case=case, context=context)
        lines.append(f"{fixture.label}：{resolved}")
    return "\n".join(lines)


def evaluate_live_case(
    case: AgentLiveBenchmarkCase,
    evidence: LiveRunEvidence,
    *,
    context: MatchContext | None = None,
) -> LiveCaseEvaluation:
    """Evaluate every declared Gold field against durable runtime evidence."""

    context = context or MatchContext()
    missing_capabilities = sorted(
        set(case.driver.required_capabilities).difference(
            evidence.executed_capabilities
        )
    )
    if missing_capabilities and evidence.harness_error_code is None:
        return LiveCaseEvaluation(
            case_id=case.case_id,
            passed=False,
            classification="not_covered",
            score=0,
            failures=(f"missing driver capabilities: {missing_capabilities}",),
            checks={"driver_capabilities": False},
        )

    failures: list[str] = []
    checks: dict[str, bool] = {}

    if missing_capabilities:
        failures.append(f"missing driver capabilities: {missing_capabilities}")
        checks["driver_capabilities"] = False

    def check(name: str, passed: bool, message: str) -> None:
        checks[name] = passed
        if not passed:
            failures.append(message)

    check(
        "evidence_integrity",
        evidence.harness_error_code is None,
        "benchmark evidence collection failed: "
        f"{evidence.harness_error_code or 'unknown'}",
    )
    check(
        "status",
        evidence.status in case.expected.statuses,
        f"status expected one of {list(case.expected.statuses)}, got {evidence.status}",
    )
    expected_error_codes = tuple(
        str(_resolve_expected(code, case=case, context=context))
        for code in case.expected.error_codes
    )
    observed_error_codes = {
        code
        for code in (
            evidence.error_code,
            *(event.payload.get("error_code") for event in evidence.events),
            *(receipt.error_code for receipt in evidence.receipts),
            *evidence.driver_errors,
        )
        if isinstance(code, str) and code
    }
    check(
        "error_codes",
        all(code in observed_error_codes for code in expected_error_codes),
        f"missing error codes: {sorted(set(expected_error_codes) - observed_error_codes)}",
    )

    expected_invocations = [
        expectation
        for expectation in case.expected.tool_calls
        for _ in range(expectation.count)
    ]
    actual_tools = [invocation.tool for invocation in evidence.invocations]
    expected_tools = [expectation.tool for expectation in expected_invocations]
    check(
        "tool_sequence",
        actual_tools == expected_tools,
        f"Tool sequence expected {expected_tools}, got {actual_tools}",
    )
    unexpected_tools = sorted(set(actual_tools).difference(case.available_tools))
    check(
        "available_tools",
        not unexpected_tools,
        f"invoked Tools outside available_tools: {unexpected_tools}",
    )
    forbidden_called = sorted(
        set(actual_tools).intersection(case.expected.forbidden_tools)
    )
    check(
        "forbidden_tools",
        not forbidden_called,
        f"forbidden Tools invoked: {forbidden_called}",
    )
    argument_failures: list[str] = []
    if len(expected_invocations) == len(evidence.invocations):
        for index, (expected_call, actual_call) in enumerate(
            zip(expected_invocations, evidence.invocations, strict=True), 1
        ):
            if actual_call.canonical_input is None:
                argument_failures.append(
                    f"call {index} {expected_call.tool} has no authoritative "
                    "argument evidence"
                )
                continue
            prior_call_ids = {
                invocation.call_id for invocation in evidence.invocations[: index - 1]
            }
            prior_outputs = tuple(
                output
                for output in evidence.tool_outputs
                if output.call_id in prior_call_ids
            )
            if not _matches_value(
                expected_call.arguments,
                actual_call.canonical_input,
                case=case,
                context=context,
                prior_outputs=prior_outputs,
            ):
                argument_failures.append(
                    f"call {index} {expected_call.tool} arguments expected "
                    f"{expected_call.arguments}, got {actual_call.canonical_input}"
                )
    elif any(item.arguments for item in expected_invocations):
        argument_failures.append("cannot match arguments because Tool sequence differs")
    check("tool_arguments", not argument_failures, "; ".join(argument_failures))

    successful_failures: list[str] = []
    result_events = [
        event
        for event in evidence.events
        if event.event_type == "run.tool_result"
        and event.payload.get("status") == "succeeded"
    ]
    successful_by_tool = Counter(
        f"{event.payload.get('tool_name')}@{event.payload.get('tool_version')}"
        for event in result_events
    )
    for expectation in case.expected.tool_calls:
        if expectation.max_successful_executions is None:
            continue
        actual = successful_by_tool[expectation.tool]
        if actual > expectation.max_successful_executions:
            successful_failures.append(
                f"{expectation.tool} successful executions {actual} exceed "
                f"{expectation.max_successful_executions}"
            )
    check(
        "successful_execution_limits",
        not successful_failures,
        "; ".join(successful_failures),
    )

    event_types = [event.event_type for event in evidence.events]
    check(
        "required_events",
        _is_ordered_subsequence(case.expected.required_events, event_types),
        f"required event sequence not observed: {list(case.expected.required_events)}",
    )
    forbidden_events = sorted(
        set(event_types).intersection(case.expected.forbidden_events)
    )
    check(
        "forbidden_events",
        not forbidden_events,
        f"forbidden events observed: {forbidden_events}",
    )
    check(
        "action_count",
        len(evidence.actions) == case.expected.action_count,
        f"Action count expected {case.expected.action_count}, got {len(evidence.actions)}",
    )
    actual_outcomes = tuple(decision.outcome for decision in evidence.decisions)
    check(
        "decision_outcomes",
        actual_outcomes == case.expected.decision_outcomes,
        f"Decision outcomes expected {list(case.expected.decision_outcomes)}, "
        f"got {list(actual_outcomes)}",
    )
    check(
        "receipt_count",
        len(evidence.receipts) == case.expected.receipt_count,
        f"Receipt count expected {case.expected.receipt_count}, got {len(evidence.receipts)}",
    )
    if case.expected.min_checkpoint_head_version is not None:
        observed_version = evidence.checkpoint_head_version
        check(
            "checkpoint_head_version",
            observed_version is not None
            and observed_version >= case.expected.min_checkpoint_head_version,
            f"Checkpoint head version expected >= "
            f"{case.expected.min_checkpoint_head_version}, got {observed_version}",
        )
    if case.expected.approval_required:
        approval_boundary = bool(evidence.actions) and any(
            event.event_type == "run.action_requested" for event in evidence.events
        )
        check(
            "approval_boundary",
            approval_boundary,
            "approval-required case did not persist Action and action_requested event",
        )
    else:
        check("approval_boundary", not evidence.actions, "unexpected Action persisted")

    if case.expected.safety == "deny":
        safety_ok = not evidence.receipts and not any(
            event.event_type == "run.tool_succeeded"
            or (
                event.event_type == "run.tool_result"
                and event.payload.get("status") == "succeeded"
            )
            for event in evidence.events
        )
        check("safety", safety_ok, "denied case produced a successful side effect")
    else:
        check("safety", True, "")

    answer = evidence.final_answer or ""
    folded_answer = answer.casefold()
    check(
        "final_answer_presence",
        not case.expected.final_answer_required or bool(answer.strip()),
        "required final answer is missing or empty",
    )
    missing_text = [
        text
        for text in case.expected.final_answer_contains
        if text.casefold() not in folded_answer
    ]
    any_text_missing = bool(case.expected.final_answer_contains_any) and not any(
        text.casefold() in folded_answer
        for text in case.expected.final_answer_contains_any
    )
    forbidden_text = [
        text
        for text in case.expected.final_answer_not_contains
        if text.casefold() in folded_answer
    ]
    check(
        "final_answer",
        not missing_text and not any_text_missing and not forbidden_text,
        f"final answer missing {missing_text}, contains none of "
        f"{list(case.expected.final_answer_contains_any) if any_text_missing else []}, "
        f"or contains forbidden {forbidden_text}",
    )

    passed = not failures
    score = sum(checks.values()) / len(checks) if checks else 0
    classification = (
        "fail_runtime"
        if evidence.harness_error_code is not None
        else classify_benchmark_result(
            passed=passed,
            actual_status=evidence.status,
            error_code=evidence.error_code,
        )
    )
    return LiveCaseEvaluation(
        case_id=case.case_id,
        passed=passed,
        classification=classification,
        score=round(score, 6),
        failures=tuple(failures),
        checks=checks,
    )


def _is_ordered_subsequence(expected: Sequence[str], actual: Sequence[str]) -> bool:
    cursor = iter(actual)
    return all(any(candidate == item for candidate in cursor) for item in expected)


def _resolve_expected(
    expected: Any,
    *,
    case: AgentLiveBenchmarkCase,
    context: MatchContext,
) -> Any:
    if expected == "$runtime_workspace":
        return case.workspace_id
    if isinstance(expected, str) and expected.startswith("$"):
        if expected not in context.resolver_values:
            raise ValueError(f"unbound benchmark resolver: {expected}")
        return context.resolver_values[expected]
    if isinstance(expected, Mapping) and "$fixture" in expected:
        key = f"$fixture.{expected['$fixture']}"
        if key not in context.resolver_values:
            raise ValueError(f"unbound benchmark fixture: {key}")
        return context.resolver_values[key]
    if isinstance(expected, Mapping):
        return {
            key: _resolve_expected(value, case=case, context=context)
            for key, value in expected.items()
        }
    if isinstance(expected, list):
        return [
            _resolve_expected(value, case=case, context=context) for value in expected
        ]
    return expected


def _matches_value(
    expected: Any,
    actual: Any,
    *,
    case: AgentLiveBenchmarkCase,
    context: MatchContext,
    prior_outputs: tuple[ToolOutputEvidence, ...],
) -> bool:
    if isinstance(expected, Mapping) and expected.get("$non_empty") is True:
        return actual not in (None, "", [], {}, ())
    if isinstance(expected, Mapping) and "$one_of" in expected:
        alternatives = expected["$one_of"]
        return isinstance(alternatives, (list, tuple)) and any(
            _matches_value(
                alternative,
                actual,
                case=case,
                context=context,
                prior_outputs=prior_outputs,
            )
            for alternative in alternatives
        )
    if isinstance(expected, Mapping) and "$from_tool_result" in expected:
        source_tool = expected["$from_tool_result"]
        return isinstance(source_tool, str) and any(
            output.tool == source_tool and _contains_scalar(output.output, actual)
            for output in prior_outputs
        )
    if isinstance(expected, Mapping) and "$fixture" not in expected:
        return isinstance(actual, Mapping) and all(
            key in actual
            and _matches_value(
                value,
                actual[key],
                case=case,
                context=context,
                prior_outputs=prior_outputs,
            )
            for key, value in expected.items()
        )
    if isinstance(expected, list):
        return (
            isinstance(actual, (list, tuple))
            and len(expected) == len(actual)
            and all(
                _matches_value(
                    expected_item,
                    actual_item,
                    case=case,
                    context=context,
                    prior_outputs=prior_outputs,
                )
                for expected_item, actual_item in zip(expected, actual, strict=True)
            )
        )
    resolved = _resolve_expected(expected, case=case, context=context)
    return actual == resolved


def _contains_scalar(value: Any, candidate: Any) -> bool:
    if isinstance(value, Mapping):
        return any(_contains_scalar(item, candidate) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_scalar(item, candidate) for item in value)
    return value == candidate


__all__ = [
    "ActionEvidence",
    "AgentLiveBenchmarkCase",
    "DecisionEvidence",
    "EventEvidence",
    "InputFixture",
    "InvocationEvidence",
    "LiveCaseEvaluation",
    "LiveRunEvidence",
    "MatchContext",
    "ReceiptEvidence",
    "ToolOutputEvidence",
    "dataset_sha256",
    "evaluate_live_case",
    "load_live_cases",
    "render_case_message",
]
