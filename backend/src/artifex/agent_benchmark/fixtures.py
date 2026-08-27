from __future__ import annotations
import hashlib
import json
from pathlib import Path
from typing import Any

class FixtureManager:
    """Strict, deterministic lookup for replay LLM/tool records."""
    def __init__(self, root: str | Path): self.root = Path(root)
    @staticmethod
    def normalized_args_hash(arguments: dict[str, Any]) -> str:
        payload = json.dumps(arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(payload.encode()).hexdigest()
    def load_json(self, relative: str | Path) -> dict[str, Any]:
        path = (self.root / relative).resolve()
        if self.root.resolve() not in path.parents:
            raise ValueError("fixture path escapes fixture root")
        if not path.exists():
            raise FileNotFoundError(path)
        return json.loads(path.read_text(encoding="utf-8"))
    def tool_result(self, tool_name: str, arguments: dict[str, Any], *, version: str = "1") -> dict[str, Any]:
        digest = self.normalized_args_hash(arguments)
        return self.load_json(Path("tools") / tool_name / f"{version}-{digest}.json")
