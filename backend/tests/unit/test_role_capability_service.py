from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest

from artifex.api.schemas.evolution import TimeWindow
from artifex.evolution.capability_schema import (
    ExtractionCohort,
    PostingObservation,
    SkillObservation,
)
from artifex.evolution.service import JobEvolutionService
from artifex.evolution.ecosystem_schema import TrendTopicSignal
from artifex.evolution.errors import JobEvolutionSemanticReviewUnavailableError
from artifex.evolution.service_types import (
    CapabilityAnalysisInput,
    CapabilityProfileRecord,
    CapabilityRunRecord,
)


class _FakeRepository:
    def __init__(self, source: CapabilityAnalysisInput) -> None:
        self.source = source
        self.saved: dict | None = None
        self.publish_kwargs: dict | None = None
        self.supplement_kwargs: dict | None = None

    async def load_analysis_input(self, **kwargs) -> CapabilityAnalysisInput:
        return self.source

    async def save_analysis(self, **kwargs) -> None:
        self.saved = kwargs

    async def get_run_for_analysis(self, **kwargs):
        return None

    async def lock_job_for_analysis(self, **kwargs) -> bool:
        return True

    async def get_latest_run(self, job_id: str):
        return None

    async def publish_profile(self, **kwargs) -> CapabilityProfileRecord:
        self.publish_kwargs = kwargs
        return CapabilityProfileRecord(
            profile_version_id="capprof_1",
            job_id="role_1",
            version=1,
            profile_hash="a" * 64,
            algorithm_version="capability-evolution/2.0",
            source_evolution_id="evol_1",
            previous_profile_version_id=None,
            published_by="reviewer",
            publish_note="ok",
            published_at=datetime(2026, 8, 24, tzinfo=UTC),
            items=(),
        )

    async def get_latest_profile(self, job_id: str):
        return None

    async def enqueue_supplement(self, **kwargs):
        self.supplement_kwargs = kwargs
        return type(
            "Supplement",
            (),
            {"supplement_run_id": "capsup_1", "status": "pending"},
        )()


class _FakeSession:
    def __init__(self) -> None:
        self.info = {"artifex_workspace_id": "ws_1"}
        self.rollback_count = 0

    async def rollback(self) -> None:
        self.rollback_count += 1


class _FakeEcosystemRepository:
    def __init__(self, signals: tuple[TrendTopicSignal, ...]) -> None:
        self.signals = signals

    async def load_latest_signals(self) -> tuple[TrendTopicSignal, ...]:
        return self.signals


class _FakeEcosystemReviewer:
    def __init__(self) -> None:
        self.calls = 0

    async def review(self, analysis, *, repository, release_before_model):
        self.calls += 1
        assert repository is not None
        await release_before_model()
        return SimpleNamespace(analysis=analysis)


class _FailingEcosystemReviewer:
    async def review(self, analysis, *, repository, release_before_model):
        await release_before_model()
        raise RuntimeError("provider rate limited")


class _SupplementSettings:
    role_capability_web_supplement_enabled = True
    agent_websearch_enabled = True
    agent_websearch_provider = "duckduckgo"

    @staticmethod
    def llm_profile(profile: str):
        assert profile == "job_extraction"
        return SimpleNamespace(model="stealth/ox-alpha")


def _source() -> CapabilityAnalysisInput:
    current_end = datetime(2026, 8, 1, tzinfo=UTC)
    cohort = ExtractionCohort("extractor", "prompt/1", "schema/1", "norm/1")
    observations: list[PostingObservation] = []
    for index in range(120):
        day_offset = 149 - int(index * 149 / 119)
        published_at = current_end - timedelta(days=day_offset)
        observations.append(
            PostingObservation(
                posting_id=f"posting_{index}",
                role_id="role_1",
                role_name="平台工程师",
                parent_role_id=None,
                published_at=published_at,
                collected_at=published_at,
                source_id=f"source_{index % 2}",
                source_weight=1.0,
                company=f"company_{index % 20}",
                content_hash=f"hash_{index}",
                role_confidence=0.95,
                cohort=cohort,
                skills=(
                    SkillObservation(
                        skill_id="skill_python",
                        skill_name="Python",
                        confidence=0.95,
                        requirement_type="required",
                        evidence_ids=(f"evidence_{index}",),
                    ),
                ),
                title="平台工程师",
            )
        )
    return CapabilityAnalysisInput(
        job_id="role_1",
        job_name="平台工程师",
        base_job_version=1,
        observations=tuple(observations),
    )


def test_service_analyzes_and_saves_separate_capability_run() -> None:
    repository = _FakeRepository(_source())
    session = _FakeSession()
    service = JobEvolutionService(repository, session)

    result = asyncio.run(
        service.analyze(
            job_id="role_1",
            baseline_window=TimeWindow(start=date(2026, 3, 5), end=date(2026, 5, 3)),
            current_window=TimeWindow(start=date(2026, 5, 4), end=date(2026, 8, 1)),
            source_ids=[],
            min_confidence=0.75,
        )
    )

    assert result is not None and result.evolution_id.startswith("evol_")
    assert repository.saved is not None
    assert repository.saved["workspace_id"] == "ws_1"
    assert repository.saved["config"].minimum_skill_confidence == 0.75
    analysis = repository.saved["analysis"]
    assert analysis.role_id == "role_1"
    assert analysis.diagnostics.ready is True
    python = next(item for item in analysis.items if item.item_id == "skill_python")
    assert python.publishable is True
    assert session.rollback_count == 1


def test_service_replays_identical_analysis_without_duplicate_run() -> None:
    repository = _FakeRepository(_source())
    existing = CapabilityRunRecord(
        evolution_id="evol_existing",
        job_id="role_1",
        job_name="平台工程师",
        baseline_start=date(2026, 3, 5),
        baseline_end=date(2026, 5, 3),
        current_start=date(2026, 5, 4),
        current_end=date(2026, 8, 1),
        status="needs_review",
        ready=True,
        analysis_version="capability-evolution/2.0",
        profile_hash="a" * 64,
        diagnostics={},
        events=(),
        candidates=(),
    )

    async def _existing(**kwargs):
        return existing

    repository.get_run_for_analysis = _existing  # type: ignore[method-assign]
    service = JobEvolutionService(repository, _FakeSession())

    result = asyncio.run(
        service.analyze(
            job_id="role_1",
            baseline_window=TimeWindow(start=date(2026, 3, 5), end=date(2026, 5, 3)),
            current_window=TimeWindow(start=date(2026, 5, 4), end=date(2026, 8, 1)),
            source_ids=[],
            min_confidence=0.75,
        )
    )

    assert result is not None and result.evolution_id == "evol_existing"
    assert repository.saved is None


def test_service_approval_publishes_profile_not_job_version() -> None:
    repository = _FakeRepository(_source())
    service = JobEvolutionService(repository, _FakeSession())

    profile = asyncio.run(
        service.approve(
            job_id="role_1",
            evolution_id="evol_1",
            reviewer="reviewer",
            approved_candidate_ids=["candidate_1"],
            rejected_candidate_ids=[],
            review_note="ok",
        )
    )

    assert profile is not None and profile.profile_version_id == "capprof_1"
    assert repository.publish_kwargs is not None
    assert repository.publish_kwargs["approved_candidate_ids"] == ["candidate_1"]


def test_service_queues_websearch_only_for_leaf_role_without_comparable_cohort() -> (
    None
):
    source = CapabilityAnalysisInput(
        job_id="role_leaf",
        job_name="平台工程师",
        observations=(),
        role_field="engineering",
        role_level="senior",
        is_leaf_role=True,
    )
    repository = _FakeRepository(source)
    service = JobEvolutionService(
        repository,
        _FakeSession(),
        _SupplementSettings(),  # type: ignore[arg-type]
    )

    result = asyncio.run(
        service.analyze(
            job_id="role_leaf",
            baseline_window=TimeWindow(start=date(2025, 1, 1), end=date(2025, 6, 30)),
            current_window=TimeWindow(start=date(2025, 7, 1), end=date(2025, 12, 31)),
            source_ids=[],
            min_confidence=0.75,
        )
    )

    assert result is not None
    assert result.ready is False
    assert result.task_id == "capsup_1"
    assert result.status == "pending"
    assert repository.supplement_kwargs is not None
    assert repository.supplement_kwargs["source_evolution_id"] == result.evolution_id
    assert (
        repository.supplement_kwargs["target_cohort"].model_name == "stealth/ox-alpha"
    )
    assert (
        repository.supplement_kwargs["target_cohort"].normalizer_version
        == "extraction-normalizer/1.2"
    )
    assert (
        "no_common_extraction_cohort"
        in repository.supplement_kwargs["trigger_reason_codes"]
    )


def test_service_does_not_websearch_parent_or_explicit_source_scope() -> None:
    source = CapabilityAnalysisInput(
        job_id="role_parent",
        job_name="工程师",
        observations=(),
        is_leaf_role=False,
    )
    repository = _FakeRepository(source)
    service = JobEvolutionService(
        repository,
        _FakeSession(),
        _SupplementSettings(),  # type: ignore[arg-type]
    )

    result = asyncio.run(
        service.analyze(
            job_id="role_parent",
            baseline_window=TimeWindow(start=date(2025, 1, 1), end=date(2025, 6, 30)),
            current_window=TimeWindow(start=date(2025, 7, 1), end=date(2025, 12, 31)),
            source_ids=["source_explicit"],
            min_confidence=0.75,
        )
    )

    assert result is not None and result.task_id == result.evolution_id
    assert repository.supplement_kwargs is None


def test_service_uses_global_ecosystem_signal_without_jd_sample_gate() -> None:
    source = CapabilityAnalysisInput(
        job_id="role_mlops",
        job_name="MLOps Engineer",
        observations=(),
        role_field="artificial_intelligence",
        role_level="senior",
        is_leaf_role=True,
    )
    repository = _FakeRepository(source)
    signal = TrendTopicSignal(
        topic_id="llm_inference_infrastructure",
        topic_name="LLM Inference Infrastructure",
        capability_id="cap_llm_inference_serving",
        capability_name="LLM 推理服务",
        lifecycle_state="rising",
        weekly_score=0.82,
        monthly_score=0.74,
        quarterly_score=0.61,
        momentum=0.24,
        confidence=0.91,
        independent_event_count=4,
        source_count=4,
        source_role_count=4,
        practice_source_count=2,
        entity_count=3,
        evidence_ids=("eco_ev_1", "eco_ev_2", "eco_ev_3"),
        event_ids=("eco_event_1", "eco_event_2", "eco_event_3"),
        source_types=("github", "hackernews", "devto", "stackoverflow"),
        source_roles=(
            "project_discovery",
            "early_discussion",
            "practitioner_adoption",
            "usage_confirmation",
        ),
        entities=("vllm-project/vllm", "sgl-project/sglang", "nvidia/tensorrt-llm"),
        first_seen_at=datetime(2026, 5, 1, tzinfo=UTC),
        last_seen_at=datetime(2026, 8, 24, tzinfo=UTC),
        reason_codes=("multi_window_cross_source_growth",),
    )
    reviewer = _FakeEcosystemReviewer()
    service = JobEvolutionService(
        repository,
        _FakeSession(),
        SimpleNamespace(ecosystem_trend_semantic_review_enabled=True),  # type: ignore[arg-type]
        ecosystem_repository=_FakeEcosystemRepository((signal,)),  # type: ignore[arg-type]
        ecosystem_reviewer=reviewer,  # type: ignore[arg-type]
    )

    result = asyncio.run(
        service.analyze(
            job_id="role_mlops",
            baseline_window=TimeWindow(start=date(2025, 1, 1), end=date(2025, 6, 30)),
            current_window=TimeWindow(start=date(2025, 7, 1), end=date(2025, 12, 31)),
            source_ids=[],
            min_confidence=0.75,
        )
    )

    assert result is not None and result.ready is True
    assert repository.saved is not None
    analysis = repository.saved["analysis"]
    assert analysis.algorithm_version == "capability-evolution/3.2"
    assert analysis.diagnostics.jd_ready is False
    assert analysis.diagnostics.ecosystem_ready is True
    assert analysis.diagnostics.evidence_mode == "ecosystem_only"
    item = next(
        value
        for value in analysis.items
        if value.item_id == "cap_model_serving_operations"
    )
    assert item.name == "模型服务与推理运维"
    assert item.current.posting_support_count == 0
    assert item.publishable is True
    assert reviewer.calls == 1


def test_service_never_saves_unreviewed_results_when_llm_review_fails() -> None:
    repository = _FakeRepository(_source())
    service = JobEvolutionService(
        repository,
        _FakeSession(),
        SimpleNamespace(ecosystem_trend_semantic_review_enabled=True),  # type: ignore[arg-type]
        ecosystem_repository=_FakeEcosystemRepository(()),  # type: ignore[arg-type]
        ecosystem_reviewer=_FailingEcosystemReviewer(),  # type: ignore[arg-type]
    )

    with pytest.raises(
        JobEvolutionSemanticReviewUnavailableError, match="语义审核不可用"
    ):
        asyncio.run(
            service.analyze(
                job_id="role_1",
                baseline_window=TimeWindow(
                    start=date(2026, 3, 5),
                    end=date(2026, 5, 3),
                ),
                current_window=TimeWindow(
                    start=date(2026, 5, 4),
                    end=date(2026, 8, 1),
                ),
                source_ids=["source_explicit"],
                min_confidence=0.75,
            )
        )

    assert repository.saved is None
    assert repository.supplement_kwargs is None


def test_service_never_saves_unreviewed_results_when_reviewer_is_missing() -> None:
    repository = _FakeRepository(_source())
    service = JobEvolutionService(
        repository,
        _FakeSession(),
        SimpleNamespace(ecosystem_trend_semantic_review_enabled=True),  # type: ignore[arg-type]
        ecosystem_repository=_FakeEcosystemRepository(()),  # type: ignore[arg-type]
    )

    with pytest.raises(
        JobEvolutionSemanticReviewUnavailableError, match="审核器未配置"
    ):
        asyncio.run(
            service.analyze(
                job_id="role_1",
                baseline_window=TimeWindow(
                    start=date(2026, 3, 5),
                    end=date(2026, 5, 3),
                ),
                current_window=TimeWindow(
                    start=date(2026, 5, 4),
                    end=date(2026, 8, 1),
                ),
                source_ids=["source_explicit"],
                min_confidence=0.75,
            )
        )

    assert repository.saved is None
    assert repository.supplement_kwargs is None


def test_single_current_jd_confirms_ecosystem_trend_without_fake_baseline() -> None:
    current = datetime(2026, 7, 10, tzinfo=UTC)
    source = CapabilityAnalysisInput(
        job_id="role_backend",
        job_name="后端开发工程师",
        observations=(
            PostingObservation(
                posting_id="posting_current",
                role_id="role_backend",
                role_name="后端开发工程师",
                parent_role_id=None,
                published_at=current,
                collected_at=current,
                source_id="source_current",
                source_weight=1.0,
                company=None,
                content_hash="hash_current",
                role_confidence=0.95,
                cohort=ExtractionCohort(
                    "extractor",
                    "prompt/1",
                    "schema/1",
                    "norm/1",
                ),
                skills=(
                    SkillObservation(
                        skill_id="skill_ai_coding",
                        skill_name="AI辅助编程",
                        confidence=0.90,
                        requirement_type="preferred",
                        evidence_ids=("evidence_current",),
                    ),
                ),
                title="后端开发工程师",
            ),
        ),
        role_field="software_development",
        role_level="intermediate",
    )
    signal = TrendTopicSignal(
        topic_id="ai_coding_workflows",
        topic_name="AI-Assisted Software Development",
        capability_id="cap_ai_assisted_development",
        capability_name="AI 辅助软件开发",
        lifecycle_state="established",
        weekly_score=0.82,
        monthly_score=0.78,
        quarterly_score=0.74,
        momentum=0.12,
        confidence=0.88,
        independent_event_count=4,
        source_count=3,
        source_role_count=3,
        practice_source_count=2,
        entity_count=3,
        evidence_ids=("eco_ev_1", "eco_ev_2", "eco_ev_3"),
        event_ids=("eco_event_1", "eco_event_2", "eco_event_3"),
        source_types=("github", "devto", "stackoverflow"),
        source_roles=(
            "project_discovery",
            "practitioner_adoption",
            "usage_confirmation",
        ),
        entities=("openai/codex", "anthropics/claude-code", "github/copilot"),
        first_seen_at=datetime(2026, 5, 1, tzinfo=UTC),
        last_seen_at=datetime(2026, 8, 24, tzinfo=UTC),
        reason_codes=("persistent_cross_role_adoption",),
    )
    repository = _FakeRepository(source)
    reviewer = _FakeEcosystemReviewer()
    service = JobEvolutionService(
        repository,
        _FakeSession(),
        SimpleNamespace(ecosystem_trend_semantic_review_enabled=True),  # type: ignore[arg-type]
        ecosystem_repository=_FakeEcosystemRepository((signal,)),  # type: ignore[arg-type]
        ecosystem_reviewer=reviewer,  # type: ignore[arg-type]
    )

    result = asyncio.run(
        service.analyze(
            job_id="role_backend",
            baseline_window=TimeWindow(start=date(2025, 1, 1), end=date(2025, 12, 31)),
            current_window=TimeWindow(start=date(2026, 1, 1), end=date(2026, 8, 24)),
            source_ids=["source_current"],
            min_confidence=0.75,
        )
    )

    assert result is not None and result.ready
    assert repository.saved is not None
    analysis = repository.saved["analysis"]
    assert not analysis.diagnostics.jd_ready
    assert analysis.diagnostics.ecosystem_ready
    candidate = next(
        item for item in analysis.items if item.item_id == "cap_ai_assisted_development"
    )
    assert candidate.publishable
    assert candidate.jd_confirmation is not None
    assert candidate.jd_confirmation["posting_count"] == 1
    assert "evidence_current" in candidate.evidence_ids
    assert reviewer.calls == 1
