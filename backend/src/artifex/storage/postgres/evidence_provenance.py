"""Read-only validation of the Evidence provenance chain.

The validator deliberately has no repair path.  Repairs must come from a
Knowledge Gate-approved import so PostgreSQL remains the source of truth and
no production evidence is silently rewritten.
"""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Collection

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from artifex.models.knowledge_store import (
    EntityEvidence,
    KnowledgeDocument,
    KnowledgeSource,
    KnowledgeVersion,
)


@dataclass(frozen=True, slots=True)
class EvidenceProvenanceIssue:
    evidence_id: str
    version_id: str | None
    document_id: str | None
    source_id: str | None
    missing: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EvidenceProvenanceReport:
    workspace_id: str
    total_evidence: int
    valid: int
    broken: int
    issues: tuple[EvidenceProvenanceIssue, ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "workspace_id": self.workspace_id,
            "total_evidence": self.total_evidence,
            "valid": self.valid,
            "broken": self.broken,
            "issues": [
                {
                    "evidence_id": item.evidence_id,
                    "version_id": item.version_id,
                    "document_id": item.document_id,
                    "source_id": item.source_id,
                    "missing": list(item.missing),
                }
                for item in self.issues
            ],
        }


async def validate_evidence_provenance(
    session: AsyncSession,
    *,
    workspace_id: str,
    version_ids: Collection[str] | None = None,
) -> EvidenceProvenanceReport:
    """Validate Evidence -> Version -> Document -> Source for one workspace."""

    statement = (
        select(
            EntityEvidence.evidence_id,
            EntityEvidence.version_id,
            KnowledgeVersion.document_id,
            KnowledgeDocument.source_id,
            KnowledgeVersion.status,
            KnowledgeDocument.status,
            KnowledgeSource.source_id,
            KnowledgeSource.status,
        )
        .select_from(EntityEvidence)
        .outerjoin(
            KnowledgeVersion,
            (KnowledgeVersion.version_id == EntityEvidence.version_id)
            & (KnowledgeVersion.workspace_id == workspace_id),
        )
        .outerjoin(
            KnowledgeDocument,
            (KnowledgeDocument.document_id == KnowledgeVersion.document_id)
            & (KnowledgeDocument.workspace_id == workspace_id),
        )
        .outerjoin(
            KnowledgeSource,
            (KnowledgeSource.source_id == KnowledgeDocument.source_id)
            & (KnowledgeSource.workspace_id == workspace_id),
        )
        .where(EntityEvidence.workspace_id == workspace_id)
        .order_by(EntityEvidence.evidence_id)
    )
    if version_ids:
        statement = statement.where(EntityEvidence.version_id.in_(version_ids))
    result = await session.execute(statement)
    issues: list[EvidenceProvenanceIssue] = []
    total = 0
    for row in result.all():
        total += 1
        (
            evidence_id,
            version_id,
            document_id,
            document_source_id,
            version_status,
            document_status,
            source_id,
            source_status,
        ) = row
        missing: list[str] = []
        if version_id is None or version_status != "active":
            missing.append("version")
        if document_id is None or document_status != "active":
            missing.append("document")
        if source_id is None or source_status != "active":
            missing.append("source")
        if missing:
            issues.append(
                EvidenceProvenanceIssue(
                    evidence_id=str(evidence_id),
                    version_id=str(version_id) if version_id is not None else None,
                    document_id=(
                        str(document_id) if document_id is not None else None
                    ),
                    source_id=(
                        str(source_id or document_source_id)
                        if (source_id or document_source_id) is not None
                        else None
                    ),
                    missing=tuple(missing),
                )
            )
    return EvidenceProvenanceReport(
        workspace_id=workspace_id,
        total_evidence=total,
        valid=total - len(issues),
        broken=len(issues),
        issues=tuple(issues),
    )


__all__ = [
    "EvidenceProvenanceIssue",
    "EvidenceProvenanceReport",
    "validate_evidence_provenance",
]
