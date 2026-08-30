from __future__ import annotations
import json
from pathlib import Path
from .models import AgentBenchmarkResult

class ArtifactWriter:
    def __init__(self, root: str | Path): self.root = Path(root)
    def write(self, results: list[AgentBenchmarkResult], metrics: dict, *, run_id: str, config: dict) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        with (self.root / "task_results.jsonl").open("w", encoding="utf-8") as f:
            for item in results:
                f.write(item.model_dump_json() + "\n")
        (self.root / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (self.root / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return self.root
