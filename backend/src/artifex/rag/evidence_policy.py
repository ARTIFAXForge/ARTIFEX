"""Deterministic post-retrieval policy for hydrated evidence candidates."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from artifex.rag.hybrid_retrieval import HybridCandidate

if TYPE_CHECKING:
    from opentelemetry.trace import Tracer


class EvidencePolicySettings(BaseSettings):
    """Runtime-tunable policy weights; invalid weights fail startup."""

    model_config = SettingsConfigDict(
        env_prefix="ARTIFEX_EVIDENCE_POLICY_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    retrieval_weight: float = Field(default=0.50, ge=0, le=1)
    confidence_weight: float = Field(default=0.20, ge=0, le=1)
    source_weight: float = Field(default=0.15, ge=0, le=1)
    freshness_weight: float = Field(default=0.10, ge=0, le=1)
    version_weight: float = Field(default=0.05, ge=0, le=1)
    unknown_freshness_score: float = Field(default=0.70, ge=0, le=1)
    enabled: bool = True

    @model_validator(mode="after")
    def validate_weights(self) -> "EvidencePolicySettings":
        total = sum(
            getattr(self, name)
            for name in (
                "retrieval_weight", "confidence_weight", "source_weight",
                "freshness_weight", "version_weight",
            )
        )
        if total > 1.0:
            raise ValueError("evidence policy weights must sum to <= 1.0")
        return self


class EvidenceRetrievalPolicy:
    """Rank already-retrieved, PostgreSQL-hydrated evidence without new I/O."""

    def __init__(self, settings: EvidencePolicySettings, tracer: "Tracer | None" = None) -> None:
        self.settings = settings
        self._tracer = tracer

    def apply(self, candidates: list[HybridCandidate], *, workspace_id: str, top_k: int) -> list[HybridCandidate]:
        if top_k < 1:
            raise ValueError("top_k must be positive")
        span = self._tracer.start_as_current_span("evidence.policy") if self._tracer else _NullSpan()
        with span as active_span:
            try:
                result = self._apply(candidates, workspace_id=workspace_id, top_k=top_k)
                if active_span:
                    active_span.set_attribute("candidate_count_before", len(candidates))
                    active_span.set_attribute("candidate_count_after", len(result))
                    active_span.set_attribute("hard_filtered_count", len(candidates) - len(result))
                    active_span.set_attribute("returned_count", len(result))
                    active_span.set_attribute("policy_enabled", self.settings.enabled)
                return result
            except Exception:
                if active_span:
                    active_span.record_exception(Exception("policy failure"))
                raise

    def _apply(self, candidates: list[HybridCandidate], *, workspace_id: str, top_k: int) -> list[HybridCandidate]:
        valid = self.filter_candidates(candidates, workspace_id=workspace_id)
        if not self.settings.enabled:
            return valid[:top_k]
        if not valid:
            return []
        retrieval = _normalize([
            item.rerank_score if item.rerank_score is not None else item.rrf_score
            for item in valid
        ])
        scored: list[HybridCandidate] = []
        for index, candidate in enumerate(valid):
            row = candidate.row
            confidence = _clamp(
                getattr(candidate.row.relation, "confidence", None)
                if candidate.row.relation is not None
                else getattr(candidate.row.entity, "confidence", None)
                if candidate.row.entity is not None
                else getattr(row.version, "quality_score", 0.0)
            )
            source = _clamp(getattr(row.source, "trust_score", 0.0))
            timestamp = (
                getattr(row.document, "published_at", None)
                or getattr(row.document, "fetched_at", None)
                or getattr(row.evidence, "created_at", None)
            )
            freshness = _freshness(timestamp, self.settings.unknown_freshness_score)
            final = (
                self.settings.retrieval_weight * retrieval[index]
                + self.settings.confidence_weight * confidence
                + self.settings.source_weight * source
                + self.settings.freshness_weight * freshness
                + self.settings.version_weight
            )
            scored.append(replace(candidate, policy_score=final, policy_metadata={
                "retrieval_score": retrieval[index], "confidence_score": confidence,
                "source_score": source, "freshness_score": freshness,
                "version_score": 1.0, "final_score": final,
                "flags": [], "reasons": _reasons(retrieval[index], confidence, source, freshness),
            }))
        scored.sort(key=lambda item: (-float(item.policy_score or 0), item.evidence_id))
        return scored[:top_k]

    @staticmethod
    def filter_candidates(
        candidates: list[HybridCandidate],
        *,
        workspace_id: str,
    ) -> list[HybridCandidate]:
        """Apply deterministic truth/provenance filters before reranking."""
        valid: list[HybridCandidate] = []
        for candidate in candidates:
            row = candidate.row
            if (
                getattr(row.evidence, "workspace_id", workspace_id) != workspace_id
                or getattr(row.document, "workspace_id", workspace_id) != workspace_id
                or getattr(row.source, "workspace_id", workspace_id) != workspace_id
                or getattr(row.version, "workspace_id", workspace_id) != workspace_id
                or getattr(row.version, "status", None) != "active"
                or getattr(row.document, "status", None) != "active"
                or getattr(row.source, "status", None) != "active"
                or not candidate.evidence_id
                or not getattr(row.evidence, "version_id", None)
                or row.evidence.version_id != row.version.version_id
                or not getattr(row.document, "document_id", None)
                or row.version.document_id != row.document.document_id
                or not getattr(row.source, "source_id", None)
                or row.document.source_id != row.source.source_id
            ):
                continue
            valid.append(candidate)
        return valid


def _clamp(value: object) -> float:
    try:
        return min(max(float(value or 0), 0.0), 1.0)
    except (TypeError, ValueError):
        return 0.0


def _normalize(values: list[float]) -> list[float]:
    if not values:
        return []
    low, high = min(values), max(values)
    if high == low:
        return [1.0] * len(values)
    return [(value - low) / (high - low) for value in values]


def _freshness(value: datetime | None, unknown: float) -> float:
    if value is None:
        return unknown
    age = max((datetime.now(UTC) - value.astimezone(UTC)).days, 0)
    return (1.0 if age <= 30 else 0.90 if age <= 90 else 0.80 if age <= 180 else 0.65 if age <= 365 else 0.50)


def _reasons(retrieval: float, confidence: float, source: float, freshness: float) -> list[str]:
    reasons = []
    if retrieval >= 0.75:
        reasons.append("high retrieval relevance")
    if confidence >= 0.75:
        reasons.append("high confidence")
    if source >= 0.75:
        reasons.append("trusted source")
    if freshness >= 0.80:
        reasons.append("recent evidence")
    return reasons


class _NullSpan:
    def __enter__(self): return None
    def __exit__(self, *_): return False


__all__ = ["EvidencePolicySettings", "EvidenceRetrievalPolicy"]
