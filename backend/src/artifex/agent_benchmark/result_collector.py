from __future__ import annotations
from .models import AgentBenchmarkCase, AgentBenchmarkResult
from .assertions import AssertionEngine

class ResultCollector:
    def __init__(self, assertions: AssertionEngine | None = None): self.assertions = assertions or AssertionEngine()
    def collect(self, case: AgentBenchmarkCase, result: AgentBenchmarkResult) -> AgentBenchmarkResult:
        success, failures = self.assertions.evaluate(case, result)
        assertion_error = "; ".join(failures)
        error = result.error
        if assertion_error:
            error = f"{error}; {assertion_error}" if error else assertion_error
        return result.model_copy(update={"success": success, "error": error})
