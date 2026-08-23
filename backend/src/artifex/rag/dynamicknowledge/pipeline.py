from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Protocol
from uuid import uuid4

from artifex.rag.contracts import *  # noqa: F403

# ruff: noqa: F405
from artifex.rag.errors import KnowledgeStoreError


class CandidateExtractor(Protocol):
    async def extract(
        self, document: FetchedDocument, evidence: tuple[EvidenceSpan, ...]
    ) -> tuple[ClaimCandidate, ...]: ...


class FixtureExtractor:
    """Deterministic extractor for tests and provider-free development."""

    def __init__(
        self, claims_by_url: dict[str, list[tuple[str, str, str]]] | None = None
    ) -> None:
        self.claims_by_url = claims_by_url or {}

    async def extract(
        self, document: FetchedDocument, evidence: tuple[EvidenceSpan, ...]
    ) -> tuple[ClaimCandidate, ...]:
        claims = self.claims_by_url.get(document.url, [])
        return tuple(
            ClaimCandidate(
                f"claim_{uuid4().hex}",
                s,
                p,
                o,
                tuple(e.evidence_id for e in evidence),
                0.9,
            )
            for s, p, o in claims
        )


def normalize_entity(value: str) -> str:
    value = " ".join(value.replace("(", " ").replace(")", " ").replace("-", " ").split()).casefold()
    aliases = {
        "mcp": "model context protocol",
        "model context protocol mcp": "model context protocol",
    }
    return aliases.get(value, value)


def resolve_claims(
    claims: tuple[ClaimCandidate, ...], aliases: dict[str, str] | None = None
) -> tuple[KnowledgeCandidate, ...]:
    aliases = {
        normalize_entity(k): normalize_entity(v) for k, v in (aliases or {}).items()
    }

    def resolve(value: str) -> str:
        return aliases.get(normalize_entity(value), normalize_entity(value))

    return tuple(
        KnowledgeCandidate(
            f"cand_{uuid4().hex}",
            resolve(c.subject),
            c.predicate,
            resolve(c.object),
            c.evidence_ids,
            evidence_count=len(c.evidence_ids),
            extraction_score=max(0.0, min(1.0, c.extraction_confidence)),
        )
        for c in claims
    )


@dataclass(frozen=True, slots=True)
class ValidationResult:
    candidate: KnowledgeCandidate
    reason: str
    independent_source_clusters: int
    source_count: int


def score_trend(
    *,
    recent_frequency: int,
    previous_frequency: int,
    independent_growth: float,
    source_diversity: float,
    recency: float,
    consistency: float,
) -> tuple[float, dict[str, float]]:
    change = min(
        1.0,
        max(
            0.0,
            (recent_frequency - previous_frequency + 1)
            / max(previous_frequency + 1, 1),
        ),
    )
    parts = {
        "recent_frequency": min(1.0, recent_frequency / 5),
        "frequency_change": change,
        "independent_source_growth": max(0, min(1, independent_growth)),
        "source_diversity": max(0, min(1, source_diversity)),
        "recency": max(0, min(1, recency)),
        "consistency": max(0, min(1, consistency)),
    }
    return sum(parts.values()) / len(parts), parts


def validate_candidate(
    candidate: KnowledgeCandidate,
    evidence: tuple[EvidenceSpan, ...],
    source_clusters: dict[str, str],
    *,
    minimum_evidence_count: int = 3,
    minimum_independent_source_clusters: int = 2,
) -> ValidationResult:
    relevant = [e for e in evidence if e.evidence_id in candidate.evidence_ids]
    domains = {
        e.source_url.split("/")[2].lower() for e in relevant if "//" in e.source_url
    }
    clusters = {source_clusters.get(e.document_id, e.document_id) for e in relevant}
    source_score = (
        sum(e.trust_score for e in relevant) / len(relevant) if relevant else 0
    )
    independence = min(1.0, len(clusters) / max(1, minimum_independent_source_clusters))
    quality = min(1.0, len(relevant) / max(1, minimum_evidence_count))
    recency = (
        1.0
        if not relevant
        else min(
            1.0,
            max(
                0.0,
                (datetime.now(UTC) - max(e.retrieved_at for e in relevant)).days / -30
                + 1,
            ),
        )
    )
    trend, components = score_trend(
        recent_frequency=len(relevant),
        previous_frequency=0,
        independent_growth=independence,
        source_diversity=min(1, len(domains) / 3),
        recency=recency,
        consistency=1.0,
    )
    confidence = (
        0.25 * source_score
        + 0.2 * independence
        + 0.15 * quality
        + 0.15 * candidate.extraction_score
        + 0.1 * 1.0
        + 0.05 * recency
        + 0.1 * trend
    )
    status = (
        KnowledgeStatus.ACCEPTED
        if len(relevant) >= minimum_evidence_count
        and len(clusters) >= minimum_independent_source_clusters
        and confidence >= 0.6
        else KnowledgeStatus.REVIEW_REQUIRED
    )
    reason = (
        f"evidence={len(relevant)}/{minimum_evidence_count}, independent_clusters={len(clusters)}/"
        f"{minimum_independent_source_clusters}, source_score={source_score:.2f}, confidence={confidence:.2f}"
    )
    return ValidationResult(
        replace(
            candidate,
            status=status,
            evidence_count=len(relevant),
            source_score=source_score,
            independence_score=independence,
            evidence_quality_score=quality,
            recency_score=recency,
            trend_score=trend,
            trend_components=components,
            final_confidence=confidence,
        ),
        reason,
        len(clusters),
        len(domains),
    )


class InMemoryVersionedStore:
    """Executable store contract; production persistence maps to existing models."""

    def __init__(self) -> None:
        self._versions: dict[str, list[KnowledgeVersion]] = defaultdict(list)

    def save(self, candidate: KnowledgeCandidate) -> KnowledgeVersion:
        if candidate.status not in (
            KnowledgeStatus.VALIDATED,
            KnowledgeStatus.ACCEPTED,
        ):
            raise KnowledgeStoreError(
                "只有 validated/accepted candidate 可以写入版本库"
            )
        key = "|".join((candidate.subject, candidate.predicate, candidate.object))
        previous = self._versions[key]
        if previous:
            previous[-1] = KnowledgeVersion(
                previous[-1].version_id,
                key,
                previous[-1].candidate,
                previous[-1].created_at,
                previous[-1].valid_from,
                utc_now(),
            )
        version = KnowledgeVersion(f"kver_{uuid4().hex}", key, candidate)
        self._versions[key].append(version)
        return version

    def history(self, key: str) -> tuple[KnowledgeVersion, ...]:
        return tuple(self._versions.get(key, ()))

    def current(self) -> tuple[KnowledgeCandidate, ...]:
        return tuple(v[-1].candidate for v in self._versions.values() if v)


def detect_changes(
    previous: set[tuple[str, str, str]],
    current: set[tuple[str, str, str]],
    *,
    removal_confirmed: bool = False,
) -> dict[ChangeType, set[tuple[str, str, str]]]:
    """Compare observations without declaring disappearance as deletion by default."""
    return {
        ChangeType.ADDED: current - previous,
        (
            ChangeType.REMOVED
            if removal_confirmed
            else ChangeType.REMOVAL_REQUIRES_LONGER_OBSERVATION
        ): previous - current,
        ChangeType.UNCHANGED: current & previous,
        ChangeType.MODIFIED: set(),
    }


__all__ = [name for name in globals() if not name.startswith("_")]
