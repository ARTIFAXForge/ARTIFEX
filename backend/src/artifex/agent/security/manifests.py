"""Runtime-owned security metadata, separate from Planner-visible tool names."""

from __future__ import annotations

from pydantic import Field
from artifex.agent.contracts import RiskLevel, StrictContract
from artifex.agent.security.capability import NetworkPolicy


class ToolSecurityManifest(StrictContract):
    tool: str
    operation: str
    default_risk: RiskLevel
    read_resources: frozenset[str] = frozenset()
    write_resources: frozenset[str] = frozenset()
    network_required: bool = False
    network_policy: NetworkPolicy = NetworkPolicy.NONE
    persistent_side_effect: bool = False
    supports_preview: bool = False
    supports_idempotency: bool = True
    approval_required: bool = False
    max_records_per_call: int | None = Field(default=None, ge=1)
    destructive: bool = False


def default_manifests() -> dict[str, ToolSecurityManifest]:
    return {
        "jobs.search": ToolSecurityManifest(tool="jobs.search", operation="read", default_risk=RiskLevel.R0, read_resources=frozenset({"jobs"})),
        "emerging_jobs.candidates": ToolSecurityManifest(tool="emerging_jobs.candidates", operation="read", default_risk=RiskLevel.R0, read_resources=frozenset({"emerging_jobs"})),
        "emerging_jobs.analyze": ToolSecurityManifest(tool="emerging_jobs.analyze", operation="analysis", default_risk=RiskLevel.R1, read_resources=frozenset({"jobs", "knowledge"})),
        "web.search": ToolSecurityManifest(tool="web.search", operation="external_read", default_risk=RiskLevel.R1, network_required=True, network_policy=NetworkPolicy.WEB_SEARCH_ONLY, read_resources=frozenset({"web"})),
        "matching.create_match": ToolSecurityManifest(tool="matching.create_match", operation="persistent_write", default_risk=RiskLevel.R2, write_resources=frozenset({"matches"}), persistent_side_effect=True, approval_required=True),
        "graphs.generate_job": ToolSecurityManifest(tool="graphs.generate_job", operation="persistent_write", default_risk=RiskLevel.R2, write_resources=frozenset({"job_graphs"}), persistent_side_effect=True, approval_required=True),
        "job_postings.import": ToolSecurityManifest(tool="job_postings.import", operation="persistent_write", default_risk=RiskLevel.R3, write_resources=frozenset({"job_postings"}), persistent_side_effect=True, supports_preview=True, approval_required=True, max_records_per_call=100),
        "data_sources.create": ToolSecurityManifest(tool="data_sources.create", operation="persistent_write", default_risk=RiskLevel.R3, write_resources=frozenset({"data_sources"}), persistent_side_effect=True, supports_preview=True, approval_required=True),
    }
