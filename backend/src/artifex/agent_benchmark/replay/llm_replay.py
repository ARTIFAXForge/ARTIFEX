from __future__ import annotations
import hashlib
import json
from pathlib import Path

class StrictLLMReplay:
    def __init__(self, path: str | Path): self.records = json.loads(Path(path).read_text(encoding="utf-8"))
    def response(self, *, agent_version: str, model: str, prompt_version: str, tool_schema_version: str, conversation: object, step_index: int):
        key = hashlib.sha256(json.dumps([agent_version, model, prompt_version, tool_schema_version, conversation, step_index], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        record = self.records.get(key) if isinstance(self.records, dict) else next((r for r in self.records if r.get("request_hash") == key), None)
        if record is None:
            raise KeyError(f"strict replay response missing: {key}")
        return record["response"]
