from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import SecretStr
import pytest

from artifex.core.settings import LLMProfileSettings
from artifex.evolution.capability_engine import analyze_role_capabilities
from artifex.evolution.ecosystem_engine import build_trend_signals
from artifex.evolution.ecosystem_reviewer import EcosystemImpactReviewer
from artifex.evolution.ecosystem_schema import EcosystemEvidence
from artifex.evolution.hybrid_engine import combine_ecosystem_with_jd_analysis
from artifex.llm.runtime import StructuredOutputRetry
from tests.fakes import FakeStructuredLLMRuntime


NOW = datetime(2026, 8, 25, tzinfo=UTC)


class _FakeRepository:
    def __init__(self, evidence: tuple[EcosystemEvidence, ...]) -> None:
        self.evidence = {item.evidence_id: item for item in evidence}
        self.job_evidence: dict[str, str] = {}
        self.cache: dict[str, Any] | None = None
        self.put_calls = 0

    async def get_evidence_batch(
        self,
        evidence_ids: tuple[str, ...],
    ) -> tuple[EcosystemEvidence, ...]:
        return tuple(
            self.evidence[value] for value in evidence_ids if value in self.evidence
        )

    async def get_semantic_cache(self, **_: Any) -> dict[str, Any] | None:
        return self.cache

    async def get_job_evidence_batch(
        self,
        evidence_ids: tuple[str, ...],
    ) -> dict[str, str]:
        return {
            evidence_id: self.job_evidence[evidence_id]
            for evidence_id in evidence_ids
            if evidence_id in self.job_evidence
        }

    async def put_semantic_cache(self, **values: Any) -> None:
        self.put_calls += 1
        self.cache = dict(values["result_payload"])


def _profile() -> LLMProfileSettings:
    return LLMProfileSettings(
        base_url="https://llm.example.com/v1",
        api_key=SecretStr("unit-test"),
        model="review-model",
        timeout_seconds=30,
        max_retries=1,
        temperature=0,
    )


def _evidence() -> tuple[EcosystemEvidence, ...]:
    values = (
        ("github", "project_discovery", "vllm", "vllm-project/vllm"),
        ("devto", "practitioner_adoption", "sglang", "sgl-project/sglang"),
        (
            "stackoverflow",
            "usage_confirmation",
            "tensorrt",
            "nvidia/tensorrt-llm",
        ),
    )
    return tuple(
        EcosystemEvidence(
            source_type=source_type,  # type: ignore[arg-type]
            source_role=source_role,  # type: ignore[arg-type]
            source_item_id=item_id,
            url=f"https://example.com/{item_id}",
            title=f"{entity} LLM inference serving",
            raw_text=f"Production deployment and operation of {entity}",
            published_at=NOW - timedelta(days=index * 10 + 1),
            collected_at=NOW,
            time_window="monthly",
            rank=index + 1,
            metrics={"engagement": 1000 - index * 100},
            canonical_entity=entity,
            entity_type="project",
            tags=("llm", "inference"),
            source_weight=0.9,
        )
        for index, (source_type, source_role, item_id, entity) in enumerate(values)
    )


def _analysis():
    jd = analyze_role_capabilities(
        (),
        role_id="role_mlops",
        role_name="MLOps Engineer",
        baseline_start=NOW - timedelta(days=180),
        baseline_end=NOW - timedelta(days=91),
        current_start=NOW - timedelta(days=90),
        current_end=NOW,
    )
    return combine_ecosystem_with_jd_analysis(
        jd,
        topic_signals=build_trend_signals(_evidence(), now=NOW),
    )


def test_reviewer_is_one_bounded_cached_role_batch() -> None:
    analysis = _analysis()
    candidate = next(item for item in analysis.items if item.ecosystem_signal)
    runtime = FakeStructuredLLMRuntime(
        {
            "decisions": [
                {
                    "candidate_id": candidate.item_id,
                    "decision": "SUPPORT",
                    "confidence": 0.91,
                    "evidence_ids": [candidate.evidence_ids[0]],
                    "explanation": "证据描述模型推理服务的生产部署和运维。",
                }
            ]
        },
        model_name="review-model",
        input_tokens=321,
        output_tokens=48,
    )
    reviewer = EcosystemImpactReviewer(runtime, _profile())
    repository = _FakeRepository(_evidence())

    first = asyncio.run(
        reviewer.review(analysis, repository=repository)  # type: ignore[arg-type]
    )
    second = asyncio.run(
        reviewer.review(analysis, repository=repository)  # type: ignore[arg-type]
    )

    reviewed = next(item for item in first.analysis.items if item.ecosystem_signal)
    assert reviewed.publishable
    assert "llm_semantic_support" in reviewed.reason_codes
    assert reviewed.ecosystem_signal["semantic_review"]["authority"] == "veto_only"
    assert reviewed.ecosystem_signal["semantic_review"]["model_name"] == "review-model"
    assert first.metrics.requests == 1
    assert first.metrics.input_tokens == 321
    assert second.metrics.cache_hits == 1
    assert first.analysis.profile_hash == second.analysis.profile_hash
    assert len(runtime.calls) == 1
    assert repository.put_calls == 1
    assert "不得创建新的能力" in runtime.calls[0]["instructions"]


def test_reviewer_can_veto_but_cannot_invent_evidence() -> None:
    analysis = _analysis()
    candidate = next(item for item in analysis.items if item.ecosystem_signal)
    repository = _FakeRepository(_evidence())
    veto_runtime = FakeStructuredLLMRuntime(
        {
            "decisions": [
                {
                    "candidate_id": candidate.item_id,
                    "decision": "REFUTE",
                    "confidence": 0.88,
                    "evidence_ids": [],
                    "explanation": "证据只支持工具热度，不能证明该岗位职责。",
                }
            ]
        }
    )
    vetoed = asyncio.run(
        EcosystemImpactReviewer(veto_runtime, _profile()).review(
            analysis,
            repository=repository,  # type: ignore[arg-type]
        )
    )
    item = next(value for value in vetoed.analysis.items if value.ecosystem_signal)
    assert not item.publishable
    assert not vetoed.analysis.diagnostics.ecosystem_ready

    hallucinating_runtime = FakeStructuredLLMRuntime(
        {
            "decisions": [
                {
                    "candidate_id": candidate.item_id,
                    "decision": "SUPPORT",
                    "confidence": 0.99,
                    "evidence_ids": ["invented"],
                    "explanation": "引用不存在的证据。",
                }
            ]
        }
    )
    with pytest.raises(StructuredOutputRetry, match="不属于输入"):
        asyncio.run(
            EcosystemImpactReviewer(hallucinating_runtime, _profile()).review(
                analysis,
                repository=_FakeRepository(_evidence()),  # type: ignore[arg-type]
            )
        )


def test_reviewer_receives_real_jd_evidence_for_role_specific_confirmation() -> None:
    analysis = _analysis()
    original = next(item for item in analysis.items if item.ecosystem_signal)
    candidate = replace(
        original,
        jd_confirmation={
            "score": 0.63,
            "posting_count": 1,
            "evidence_ids": ["ev_real_job"],
        },
        evidence_ids=(*original.evidence_ids, "ev_real_job"),
    )
    analysis = replace(
        analysis,
        items=tuple(
            candidate if item.item_id == candidate.item_id else item
            for item in analysis.items
        ),
    )
    repository = _FakeRepository(_evidence())
    repository.job_evidence["ev_real_job"] = (
        "真实岗位要求使用 coding agents 提升开发效率，并负责模型推理服务。"
    )
    runtime = FakeStructuredLLMRuntime(
        {
            "decisions": [
                {
                    "candidate_id": candidate.item_id,
                    "decision": "SUPPORT",
                    "confidence": 0.92,
                    "evidence_ids": [original.evidence_ids[0]],
                    "explanation": "真实岗位 JD 和生态证据共同支持该能力。",
                }
            ]
        }
    )

    result = asyncio.run(
        EcosystemImpactReviewer(runtime, _profile()).review(
            analysis,
            repository=repository,  # type: ignore[arg-type]
        )
    )

    reviewed = next(item for item in result.analysis.items if item.ecosystem_signal)
    assert reviewed.publishable
    assert "ev_real_job" in runtime.calls[0]["prompt"]
    assert "真实岗位要求使用 coding agents" in runtime.calls[0]["prompt"]
    assert "该岗位真实 JD" in runtime.calls[0]["instructions"]


def test_unavailable_reviewer_propagates_failure_without_semantic_cache() -> None:
    analysis = _analysis()
    repository = _FakeRepository(_evidence())

    class UnavailableRuntime:
        model_name = "review-model"

        async def run(self, **kwargs: Any) -> None:
            raise RuntimeError("provider rate limited")

    reviewer = EcosystemImpactReviewer(
        UnavailableRuntime(),  # type: ignore[arg-type]
        _profile(),
    )

    with pytest.raises(RuntimeError, match="provider rate limited"):
        asyncio.run(
            reviewer.review(analysis, repository=repository)  # type: ignore[arg-type]
        )

    assert repository.put_calls == 0
    assert repository.cache is None
