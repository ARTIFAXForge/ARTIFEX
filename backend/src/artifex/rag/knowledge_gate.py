"""Explicit production/smoke Knowledge Gate policy."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from enum import StrEnum

logger = logging.getLogger(__name__)


class KnowledgeGateProfile(StrEnum):
    PRODUCTION = "production"
    SMOKE = "smoke"


@dataclass(frozen=True, slots=True)
class KnowledgeGateConfig:
    profile: KnowledgeGateProfile = KnowledgeGateProfile.PRODUCTION
    minimum_evidence_count: int = 3
    minimum_independent_source_clusters: int = 2

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "KnowledgeGateConfig":
        values = os.environ if env is None else env
        raw = values.get("ARTIFEX_KNOWLEDGE_GATE_PROFILE", "production").strip().lower()
        try:
            profile = KnowledgeGateProfile(raw or "production")
        except ValueError as exc:
            raise ValueError(
                "ARTIFEX_KNOWLEDGE_GATE_PROFILE must be production or smoke"
            ) from exc
        config = cls(
            profile=profile,
            minimum_evidence_count=1 if profile is KnowledgeGateProfile.SMOKE else 3,
            minimum_independent_source_clusters=1 if profile is KnowledgeGateProfile.SMOKE else 2,
        )
        if profile is KnowledgeGateProfile.SMOKE:
            logger.warning(
                "KNOWLEDGE_GATE_PROFILE=SMOKE\n"
                "WARNING: Smoke knowledge gate is enabled.\n"
                "This mode is intended for development/testing only."
            )
        return config

    @property
    def name(self) -> str:
        return self.profile.value


__all__ = ["KnowledgeGateConfig", "KnowledgeGateProfile"]
