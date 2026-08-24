"""Runtime-owned capabilities. Planner input can never create or widen these."""

from __future__ import annotations

from enum import StrEnum
from pydantic import Field

from artifex.agent.contracts import RiskLevel, StrictContract


class NetworkPolicy(StrEnum):
    NONE = "none"
    WEB_SEARCH_ONLY = "web_search_only"
    ALLOWLIST = "allowlist"
    FULL = "full"


class DataEgressPolicy(StrictContract):
    allow_public_job_data: bool = True
    allow_public_skill_names: bool = True
    allow_candidate_name: bool = False
    allow_candidate_phone: bool = False
    allow_candidate_email: bool = False
    allow_resume_raw_text: bool = False
    allow_internal_ids: bool = False
    allow_credentials: bool = False


class AgentCapability(StrictContract):
    """A host/runtime-issued capability snapshot; all collections are immutable."""

    allowed_tools: frozenset[str] = frozenset()
    readable_resources: frozenset[str] = frozenset()
    writable_resources: frozenset[str] = frozenset()
    allowed_workspace_ids: frozenset[str] = frozenset()
    network_policy: NetworkPolicy = NetworkPolicy.WEB_SEARCH_ONLY
    network_allowlist: frozenset[str] = frozenset()
    data_egress_policy: DataEgressPolicy = Field(default_factory=DataEgressPolicy)
    max_risk_level: RiskLevel = RiskLevel.R2
    max_tool_calls: int = Field(default=20, ge=0)
    max_web_calls: int = Field(default=5, ge=0)
    max_write_calls: int = Field(default=3, ge=0)
    allow_bulk_write: bool = False
    allow_delete: bool = False
    allow_permission_change: bool = False
