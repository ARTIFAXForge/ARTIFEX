from __future__ import annotations

import json
from pathlib import Path
from .models import AgentBenchmarkCase

class DatasetLoader:
    """Load and validate JSONL cases; duplicate task ids are rejected."""
    def load(self, paths: list[str | Path]) -> list[AgentBenchmarkCase]:
        cases: list[AgentBenchmarkCase] = []
        seen: set[str] = set()
        for path_value in paths:
            path = Path(path_value)
            for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    case = AgentBenchmarkCase.model_validate(json.loads(line))
                except (ValueError, json.JSONDecodeError) as exc:
                    raise ValueError(f"invalid benchmark case {path}:{line_no}: {exc}") from exc
                if case.task_id in seen:
                    raise ValueError(f"duplicate benchmark task_id: {case.task_id}")
                seen.add(case.task_id)
                cases.append(case)
        return cases

    def load_directory(self, directory: str | Path, *, category: str | None = None) -> list[AgentBenchmarkCase]:
        paths = sorted(Path(directory).glob("*.jsonl"))
        if category:
            paths = [p for p in paths if p.stem == category]
        return self.load(paths)
