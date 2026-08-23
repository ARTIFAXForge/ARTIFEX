from __future__ import annotations
from artifex.rag.contracts import (
    EntityType,
    GraphProjection,
    KnowledgeCandidate,
    RelationType,
)


def project_candidate(
    candidate: KnowledgeCandidate,
    *,
    subject_type: EntityType = EntityType.OCCUPATION,
    object_type: EntityType = EntityType.SKILL,
) -> tuple[GraphProjection, GraphProjection]:
    relation_id = f"rel_{candidate.candidate_id}"
    common = dict(
        description=None,
        relation_id=relation_id,
        source_entity_id=f"entity:{candidate.subject}",
        target_entity_id=f"entity:{candidate.object}",
        relation_type=RelationType(candidate.predicate),
        evidence_ids=candidate.evidence_ids,
        confidence=candidate.final_confidence,
        valid_from=candidate.first_seen_at,
        valid_to=None,
        metadata={"status": candidate.status.value},
    )
    source = GraphProjection(
        f"entity:{candidate.subject}", subject_type, candidate.subject, **common
    )
    target = GraphProjection(
        f"entity:{candidate.object}", object_type, candidate.object, **common
    )
    return source, target


__all__ = ["project_candidate"]
