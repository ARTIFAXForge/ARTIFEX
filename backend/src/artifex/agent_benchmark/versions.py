from __future__ import annotations
from pydantic import BaseModel, ConfigDict

class AgentVersionManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    agent_version: str
    runtime_version: str
    prompt_version: str
    tool_schema_version: str
    model: str | None = None

class VersionResolver:
    def resolve(self, manifest: AgentVersionManifest) -> AgentVersionManifest: return manifest
