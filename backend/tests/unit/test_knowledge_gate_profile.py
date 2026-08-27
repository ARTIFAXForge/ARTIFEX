import logging

import pytest

from artifex.rag.knowledge_gate import KnowledgeGateConfig, KnowledgeGateProfile


def test_gate_defaults_to_production() -> None:
    config = KnowledgeGateConfig.from_env({})

    assert config.profile is KnowledgeGateProfile.PRODUCTION
    assert config.minimum_evidence_count == 3
    assert config.minimum_independent_source_clusters == 2


def test_smoke_profile_only_lowers_the_two_thresholds(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        config = KnowledgeGateConfig.from_env({"ARTIFEX_KNOWLEDGE_GATE_PROFILE": "smoke"})

    assert config.profile is KnowledgeGateProfile.SMOKE
    assert config.minimum_evidence_count == 1
    assert config.minimum_independent_source_clusters == 1
    assert "Smoke knowledge gate is enabled" in caplog.text


def test_unknown_profile_is_rejected() -> None:
    with pytest.raises(ValueError, match="production or smoke"):
        KnowledgeGateConfig.from_env({"ARTIFEX_KNOWLEDGE_GATE_PROFILE": "unsafe"})
