"""Runtime-owned security metadata, separate from Planner-visible tool names."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING

from pydantic import Field

from artifex.agent.contracts import RiskLevel, SideEffectKind, StrictContract
from artifex.agent.security.capability import NetworkPolicy

if TYPE_CHECKING:
    from artifex.agent.tools.spec import RegisteredTool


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
        "jobs.search": ToolSecurityManifest(
            tool="jobs.search",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"jobs"}),
            max_records_per_call=20,
        ),
        "jobs.quality": ToolSecurityManifest(
            tool="jobs.quality",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"jobs", "quality"}),
            max_records_per_call=1,
        ),
        "jobs.status": ToolSecurityManifest(
            tool="jobs.status",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"jobs", "quality", "job_status"}),
            max_records_per_call=1,
        ),
        "jobs.evolution.get": ToolSecurityManifest(
            tool="jobs.evolution.get",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"jobs", "evolution"}),
            max_records_per_call=20,
        ),
        "skills.search": ToolSecurityManifest(
            tool="skills.search",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"skills"}),
            max_records_per_call=20,
        ),
        "fields.search": ToolSecurityManifest(
            tool="fields.search",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"fields"}),
            max_records_per_call=20,
        ),
        "data_sources.search": ToolSecurityManifest(
            tool="data_sources.search",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"data_sources"}),
            max_records_per_call=20,
        ),
        "resumes.search": ToolSecurityManifest(
            tool="resumes.search",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"resumes"}),
            max_records_per_call=20,
        ),
        "resumes.profile": ToolSecurityManifest(
            tool="resumes.profile",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"resumes"}),
            max_records_per_call=20,
        ),
        "matching.search": ToolSecurityManifest(
            tool="matching.search",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"matches"}),
            max_records_per_call=20,
        ),
        "recommendations.get": ToolSecurityManifest(
            tool="recommendations.get",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"matches", "recommendations"}),
            max_records_per_call=12,
        ),
        "learning_paths.get": ToolSecurityManifest(
            tool="learning_paths.get",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"matches", "learning_paths"}),
            max_records_per_call=15,
        ),
        "imports.status": ToolSecurityManifest(
            tool="imports.status",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"imports"}),
            max_records_per_call=20,
        ),
        "source_discovery.runs": ToolSecurityManifest(
            tool="source_discovery.runs",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"source_discovery", "data_sources"}),
            max_records_per_call=20,
        ),
        "evaluations.get": ToolSecurityManifest(
            tool="evaluations.get",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"evaluations"}),
            max_records_per_call=1,
        ),
        "ecosystem.trends": ToolSecurityManifest(
            tool="ecosystem.trends",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"ecosystem_trends"}),
            max_records_per_call=20,
        ),
        "emerging_jobs.candidates": ToolSecurityManifest(
            tool="emerging_jobs.candidates",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"emerging_jobs"}),
            max_records_per_call=100,
        ),
        "emerging_jobs.analyze": ToolSecurityManifest(
            tool="emerging_jobs.analyze",
            operation="persistent_write",
            default_risk=RiskLevel.R2,
            read_resources=frozenset({"jobs", "knowledge"}),
            write_resources=frozenset({"emerging_jobs"}),
            persistent_side_effect=True,
            approval_required=True,
        ),
        "web.search": ToolSecurityManifest(
            tool="web.search",
            operation="external_read",
            default_risk=RiskLevel.R1,
            network_required=True,
            network_policy=NetworkPolicy.WEB_SEARCH_ONLY,
            read_resources=frozenset({"web"}),
        ),
        "matching.create_match": ToolSecurityManifest(
            tool="matching.create_match",
            operation="persistent_write",
            default_risk=RiskLevel.R2,
            write_resources=frozenset({"matches"}),
            persistent_side_effect=True,
            approval_required=True,
        ),
        "graphs.generate_job": ToolSecurityManifest(
            tool="graphs.generate_job",
            operation="persistent_write",
            default_risk=RiskLevel.R2,
            write_resources=frozenset({"job_graphs"}),
            persistent_side_effect=True,
            approval_required=True,
        ),
        "graphs.get_job": ToolSecurityManifest(
            tool="graphs.get_job",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"jobs", "skills", "job_graphs"}),
            max_records_per_call=20,
        ),
        "graphs.get_field": ToolSecurityManifest(
            tool="graphs.get_field",
            operation="read",
            default_risk=RiskLevel.R1,
            read_resources=frozenset({"fields", "jobs", "skills", "job_graphs"}),
            max_records_per_call=10,
        ),
        "job_postings.import": ToolSecurityManifest(
            tool="job_postings.import",
            operation="persistent_write",
            default_risk=RiskLevel.R2,
            write_resources=frozenset({"job_postings"}),
            persistent_side_effect=True,
            supports_preview=True,
            approval_required=True,
            max_records_per_call=20,
        ),
        "data_sources.create": ToolSecurityManifest(
            tool="data_sources.create",
            operation="persistent_write",
            default_risk=RiskLevel.R2,
            write_resources=frozenset({"data_sources"}),
            persistent_side_effect=True,
            supports_preview=True,
            approval_required=True,
        ),
    }


def validate_manifest_alignment(
    tools: Iterable[RegisteredTool],
    manifests: Mapping[str, ToolSecurityManifest],
) -> None:
    """Fail closed when executable Tool contracts drift from host safety policy."""

    registered: set[str] = set()
    for tool in tools:
        contract = tool.spec.contract
        manifest = manifests.get(contract.name)
        if manifest is None:
            raise ValueError(f"Tool {contract.name}@{contract.version} has no security manifest")
        if manifest.default_risk != contract.risk_level:
            raise ValueError(
                f"Tool {contract.name}@{contract.version} security risk does not "
                "match its immutable Tool contract"
            )
        persistent = contract.side_effect_kind is not SideEffectKind.NONE
        if manifest.persistent_side_effect != persistent:
            raise ValueError(
                f"Tool {contract.name}@{contract.version} security side effects "
                "do not match its immutable Tool contract"
            )
        if persistent != bool(manifest.write_resources):
            raise ValueError(
                f"Tool {contract.name}@{contract.version} writable resources "
                "do not match its side-effect boundary"
            )
        if persistent and not manifest.approval_required:
            raise ValueError(
                f"Tool {contract.name}@{contract.version} writes without formal approval"
            )
        registered.add(contract.name)
    unexpected = set(manifests) - registered
    if unexpected:
        raise ValueError(
            "Security manifests reference unregistered Tools: "
            + ", ".join(sorted(unexpected))
        )


__all__ = ["ToolSecurityManifest", "default_manifests", "validate_manifest_alignment"]
