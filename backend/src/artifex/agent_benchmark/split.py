from __future__ import annotations
from dataclasses import dataclass
from .models import AgentBenchmarkCase

@dataclass(frozen=True)
class BenchmarkSplit:
    train: tuple[str, ...] = ()
    validation: tuple[str, ...] = ()
    test: tuple[str, ...] = ()

def validate_split(cases: list[AgentBenchmarkCase], split: BenchmarkSplit) -> None:
    known = {c.task_id for c in cases}
    groups = {"train": split.train, "validation": split.validation, "test": split.test}
    for name, ids in groups.items():
        if len(ids) != len(set(ids)):
            raise ValueError(f"split {name} contains duplicate task ids")
        missing = set(ids) - known
        if missing:
            raise ValueError(f"split {name} references unknown task ids: {sorted(missing)}")
    if set(split.train) & set(split.validation) or set(split.train) & set(split.test) or set(split.validation) & set(split.test):
        raise ValueError("benchmark split groups must be disjoint")
