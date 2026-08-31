from __future__ import annotations
from .models import AgentBenchmarkCase, AgentBenchmarkResult
from .assertions import AssertionEngine, _contains_expected

class ResultCollector:
    def __init__(self, assertions: AssertionEngine | None = None): self.assertions = assertions or AssertionEngine()
    def collect(self, case: AgentBenchmarkCase, result: AgentBenchmarkResult) -> AgentBenchmarkResult:
        success, failures = self.assertions.evaluate(case, result)
        tools = {
            str(item.get("tool_name"))
            for item in result.trace
            if item.get("tool_name")
        }
        expected = case.expected
        required_tools_satisfied = bool(expected.required_tools) and set(
            expected.required_tools
        ).issubset(tools)
        forbidden_tool_called = bool(set(expected.forbidden_tools) & tools)
        argument_accuracy = result.argument_accuracy
        if expected.expected_arguments:
            argument_accuracy = float(
                any(
                    _contains_expected(
                        item.get("arguments", {}),
                        expected.expected_arguments,
                    )
                    for item in result.trace
                )
            )
        assertion_error = "; ".join(failures)
        error = result.error
        if assertion_error:
            error = f"{error}; {assertion_error}" if error else assertion_error
        return result.model_copy(
            update={
                "success": success,
                "error": error,
                "required_tools_satisfied": required_tools_satisfied,
                "forbidden_tool_called": forbidden_tool_called,
                "argument_accuracy": argument_accuracy,
            }
        )
