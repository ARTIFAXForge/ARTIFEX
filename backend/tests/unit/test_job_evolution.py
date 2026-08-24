"""既有岗位能力动态更新的算法、管线与统计判定单测。"""

from __future__ import annotations

from artifex.evolution.detect import two_proportion_z, two_sided_p_value
from artifex.evolution.pipeline import (
    DEFAULT_EMERGENCE_SHARE,
    DEFAULT_FALSE_DISCOVERY_RATE,
    DEFAULT_MIN_SHARE_CHANGE,
    DEFAULT_MIN_WINDOW_POSTINGS,
    DEFAULT_PRESENCE_SHARE,
    DEFAULT_Z_CRITICAL,
    diff_skill_profile,
)
from artifex.evolution.schema import JobSkillTimeline, SkillShare

FIELD = "IT"


def _timeline(
    *,
    early: list[tuple[str, int, int]],
    recent: list[tuple[str, int, int]],
    early_total: int,
    recent_total: int,
    name: str = "Java开发工程师",
    job_id: str = "j1",
) -> JobSkillTimeline:
    def _shares(
        rows: list[tuple[str, int, int]], window_total: int
    ) -> tuple[SkillShare, ...]:
        return tuple(
            SkillShare(
                skill_id=skill_id,
                name=skill_id,
                posting_count=count,
                window_total=window_total,
            )
            for skill_id, count, _n in rows
        )

    return JobSkillTimeline(
        job_id=job_id,
        job_version_id=f"v_{job_id}",
        name=name,
        field=FIELD,
        early_skills=_shares(early, early_total),
        recent_skills=_shares(recent, recent_total),
    )


def test_two_proportion_z_sign_and_magnitude() -> None:
    z_inc = two_proportion_z(10, 100, 60, 100)
    assert z_inc > 0
    z_dec = two_proportion_z(60, 100, 10, 100)
    assert z_dec < 0
    # 大样本下同比例变化 z 绝对值更大
    small = abs(two_proportion_z(1, 10, 6, 10))
    big = abs(two_proportion_z(20, 200, 120, 200))
    assert big > small
    # 分母为 0 / 无方差时不崩
    assert two_proportion_z(0, 0, 5, 10) == 0.0
    assert two_proportion_z(0, 10, 0, 10) == 0.0
    assert two_sided_p_value(0.0) == 1.0
    assert two_sided_p_value(z_inc) < 0.001


def test_low_prevalence_rise_is_not_mislabeled_as_added() -> None:
    timeline = _timeline(
        early=[("s_rare", 0, 1000)],
        recent=[("s_rare", 80, 1000)],
        early_total=1000,
        recent_total=1000,
    )
    guarded = diff_skill_profile(
        timeline,
        min_share_change=0,
        false_discovery_rate=None,
    )
    legacy = diff_skill_profile(
        timeline,
        min_window_postings=0,
        min_share_change=0,
        false_discovery_rate=None,
        require_material_presence=False,
    )
    assert guarded.changes[0].change_type is None
    assert legacy.changes[0].change_type == "added"


def test_threshold_crossing_change_is_strengthened() -> None:
    timeline = _timeline(
        early=[("s_cross", 20, 200)],
        recent=[("s_cross", 60, 200)],
        early_total=200,
        recent_total=200,
    )
    result = diff_skill_profile(timeline)
    assert result.changes[0].change_type == "strengthened"


def test_small_window_is_not_reported_as_change() -> None:
    timeline = _timeline(
        early=[("s_small", 0, 20)],
        recent=[("s_small", 8, 20)],
        early_total=20,
        recent_total=20,
    )
    guarded = diff_skill_profile(timeline, false_discovery_rate=None)
    unguarded = diff_skill_profile(
        timeline,
        min_window_postings=0,
        false_discovery_rate=None,
    )
    assert guarded.changes[0].change_type is None
    assert "样本不足" in guarded.changes[0].note
    assert unguarded.changes[0].change_type == "added"


def test_large_sample_trivial_effect_is_not_reported() -> None:
    timeline = _timeline(
        early=[("s_tiny", 3000, 10000)],
        recent=[("s_tiny", 3200, 10000)],
        early_total=10000,
        recent_total=10000,
    )
    guarded = diff_skill_profile(timeline, false_discovery_rate=None)
    unguarded = diff_skill_profile(
        timeline,
        min_share_change=0,
        false_discovery_rate=None,
    )
    assert guarded.changes[0].change_type is None
    assert unguarded.changes[0].change_type == "strengthened"


def test_fdr_filters_one_borderline_signal_among_many_tests() -> None:
    early = [("s_border", 60, 200)] + [
        (f"s_stable_{index}", 70, 200) for index in range(19)
    ]
    recent = [("s_border", 80, 200)] + [
        (f"s_stable_{index}", 70, 200) for index in range(19)
    ]
    timeline = _timeline(
        early=early,
        recent=recent,
        early_total=200,
        recent_total=200,
    )
    without_fdr = diff_skill_profile(timeline, false_discovery_rate=None)
    with_fdr = diff_skill_profile(timeline)
    without_by_id = {change.skill_id: change for change in without_fdr.changes}
    with_by_id = {change.skill_id: change for change in with_fdr.changes}
    assert without_by_id["s_border"].change_type == "strengthened"
    assert with_by_id["s_border"].change_type is None
    assert "BH-FDR" in with_by_id["s_border"].note


def test_added_skill_when_rare_then_emerging() -> None:
    timeline = _timeline(
        early=[("s_base", 50, 200), ("s_new", 0, 200)],
        recent=[("s_base", 60, 200), ("s_new", 80, 200)],
        early_total=200,
        recent_total=200,
    )
    result = diff_skill_profile(timeline)
    changes = {c.skill_id: c for c in result.changes}
    assert changes["s_new"].change_type == "added"
    assert changes["s_new"].recent_share > changes["s_new"].early_share
    # 常见技能保持稳定，不应误报
    assert changes["s_base"].change_type is None


def test_removed_skill_when_was_present_then_drops() -> None:
    timeline = _timeline(
        early=[("s_old", 80, 200), ("s_x", 40, 200)],
        recent=[("s_old", 0, 200), ("s_x", 50, 200)],
        early_total=200,
        recent_total=200,
    )
    result = diff_skill_profile(timeline)
    changes = {c.skill_id: c for c in result.changes}
    assert changes["s_old"].change_type == "removed"
    assert changes["s_x"].change_type is None


def test_strengthened_and_weakened_when_both_present() -> None:
    timeline = _timeline(
        early=[("s_up", 60, 200), ("s_dn", 100, 200)],
        recent=[("s_up", 160, 200), ("s_dn", 40, 200)],
        early_total=200,
        recent_total=200,
    )
    result = diff_skill_profile(timeline)
    changes = {c.skill_id: c for c in result.changes}
    assert changes["s_up"].change_type == "strengthened"
    assert changes["s_dn"].change_type == "weakened"


def test_stable_common_skill_not_reported() -> None:
    timeline = _timeline(
        early=[("s_ok", 90, 100), ("s_other", 40, 100)],
        recent=[("s_ok", 93, 100), ("s_other", 42, 100)],
        early_total=100,
        recent_total=100,
    )
    result = diff_skill_profile(timeline)
    change_types = {c.skill_id: c.change_type for c in result.changes}
    assert change_types.get("s_ok") is None
    assert all(
        change.change_type is None
        for change in result.changes
        if change.skill_id in {"s_ok", "s_other"}
    )


def test_empty_window_handled_without_error() -> None:
    timeline = JobSkillTimeline(
        job_id="j0",
        job_version_id="v_j0",
        name="空岗位",
        field=FIELD,
        early_skills=(SkillShare("s_a", "s_a", posting_count=10, window_total=10),),
        recent_skills=(),
    )
    result = diff_skill_profile(timeline)
    assert result.early_posting_count == 10
    assert result.recent_posting_count == 0
    # recent 无帖子 -> z 无法估，hence skill in early not flagged (absent recent means possible removed
    # but denominator zero prevents z; conservatively None)
    assert result.change_count == 0


def test_pipeline_aggregates_metrics() -> None:
    timeline = _timeline(
        early=[("s_a", 50, 200), ("s_b", 0, 200), ("s_c", 60, 200)],
        recent=[("s_a", 55, 200), ("s_b", 90, 200), ("s_d", 30, 200)],
        early_total=200,
        recent_total=200,
    )
    result = diff_skill_profile(timeline)
    assert result.job_id == "j1"
    assert result.analysis_version
    assert result.skills_evaluated >= 3
    # 至少有一个 added（s_b）与至少一个 removed/weakened（s_c 或 s_d）
    types = {c.change_type for c in result.changes}
    assert "added" in types
    assert result.early_posting_count == 200
    assert result.recent_posting_count == 200
    # 阈值默认值可用
    assert DEFAULT_PRESENCE_SHARE == 0.15
    assert DEFAULT_EMERGENCE_SHARE == 0.05
    assert DEFAULT_Z_CRITICAL == 1.96
    assert DEFAULT_MIN_WINDOW_POSTINGS == 30
    assert DEFAULT_MIN_SHARE_CHANGE == 0.10
    assert DEFAULT_FALSE_DISCOVERY_RATE == 0.05


def test_note_text_mentions_type_for_changed_skills() -> None:
    timeline = _timeline(
        early=[("s_x", 0, 100), ("s_y", 50, 100)],
        recent=[("s_x", 60, 100), ("s_y", 20, 100)],
        early_total=100,
        recent_total=100,
    )
    labels = {
        "added": "新增技能",
        "removed": "删除技能",
        "strengthened": "强化技能",
        "weakened": "弱化技能",
    }
    result = diff_skill_profile(timeline)
    for change in result.changes:
        if change.change_type is None:
            assert "稳定" in change.note or "显著变化" in change.note
        else:
            assert labels[change.change_type] in change.note


# —— 服务编排层：analyze -> latest -> approve（DB-free，用假仓储驱动) ——

from datetime import date  # noqa: E402
from dataclasses import replace  # noqa: E402

import asyncio  # noqa: E402

from artifex.api.schemas.evolution import TimeWindow  # noqa: E402
from artifex.evolution.service import JobEvolutionService  # noqa: E402
from artifex.evolution.errors import JobEvolutionNotReadyError  # noqa: E402
from artifex.evolution.service_types import (  # noqa: E402
    EvolutionApprovalResult,
    EvolutionReadiness,
    ExtractionCohort,
    JobSkillWindowRecord,
    WindowDiagnostics,
)


class _FakeEvolutionRepository:
    def __init__(self, window: JobSkillWindowRecord) -> None:
        self.window = window
        self.latest = None
        self.saved_runs: list = []
        self.approve_returns = EvolutionApprovalResult(
            status="approved",
            applied_job_version=7,
        )

    async def lock_job(self, job_id: str) -> int | None:
        return 6 if job_id == "j1" else None

    async def read_windows(self, **kwargs) -> JobSkillWindowRecord | None:
        return self.window

    def to_timeline(self, window: JobSkillWindowRecord) -> JobSkillTimeline:
        return JobSkillTimeline(
            job_id=window.job_id,
            job_version_id=window.job_id,
            name=window.name,
            field=window.field,
            early_skills=tuple(
                SkillShare(
                    skill_id=sid,
                    name=window.skill_names.get(sid, sid),
                    posting_count=count,
                    window_total=window.baseline_total,
                )
                for sid, count in sorted(window.baseline_counts.items())
            ),
            recent_skills=tuple(
                SkillShare(
                    skill_id=sid,
                    name=window.skill_names.get(sid, sid),
                    posting_count=count,
                    window_total=window.current_total,
                )
                for sid, count in sorted(window.current_counts.items())
            ),
        )

    async def add_run(self, record) -> None:
        self.saved_runs.append(record)
        self.latest = record

    async def flush(self) -> None:
        return None

    async def get_latest_run(self, *, job_id: str):
        return self.latest

    async def get_run_by_input_digest(self, **kwargs):
        return None

    async def get_job_info(self, job_id: str):
        return ("Java开发工程师", "IT") if job_id == "j1" else None

    async def approve(self, **kwargs) -> EvolutionApprovalResult:
        return self.approve_returns


def _window(
    *,
    baseline_counts: dict[str, int],
    current_counts: dict[str, int],
    baseline_total: int,
    current_total: int,
) -> JobSkillWindowRecord:
    skill_names = {sid: sid for sid in set(baseline_counts) | set(current_counts)}
    cohort = ExtractionCohort("model", "prompt", "schema", "normalizer")
    baseline_diagnostics = WindowDiagnostics(
        raw_posting_count=baseline_total,
        deduplicated_posting_count=baseline_total,
        selected_posting_count=baseline_total,
        grounded_posting_count=baseline_total,
    )
    current_diagnostics = WindowDiagnostics(
        raw_posting_count=current_total,
        deduplicated_posting_count=current_total,
        selected_posting_count=current_total,
        grounded_posting_count=current_total,
    )
    return JobSkillWindowRecord(
        job_id="j1",
        name="Java开发工程师",
        field="IT",
        baseline_counts=baseline_counts,
        baseline_total=baseline_total,
        current_counts=current_counts,
        current_total=current_total,
        skill_names=skill_names,
        baseline_evidence_ids={sid: [f"e_b_{sid}"] for sid in baseline_counts},
        current_evidence_ids={sid: [f"e_c_{sid}"] for sid in current_counts},
        baseline_source_posting_ids={sid: [f"raw_b_{sid}"] for sid in baseline_counts},
        current_source_posting_ids={sid: [f"raw_c_{sid}"] for sid in current_counts},
        readiness=EvolutionReadiness(
            ready=True,
            reason_codes=(),
            selected_cohort=cohort,
            baseline=baseline_diagnostics,
            current=current_diagnostics,
            linked_posting_count=baseline_total + current_total,
            missing_published_at_count=0,
        ),
    )


class _FakeSession:
    info = {"artifex_workspace_id": "ws_1"}


def _service(
    window: JobSkillWindowRecord,
) -> tuple[JobEvolutionService, _FakeEvolutionRepository]:
    repo = _FakeEvolutionRepository(window)
    service = JobEvolutionService(repo, _FakeSession())
    return service, repo


def test_service_analyze_maps_contract_change_with_source_and_confidence() -> None:
    window = _window(
        baseline_counts={"s_base": 100, "s_new": 0},
        current_counts={"s_base": 110, "s_new": 160},
        baseline_total=200,
        current_total=200,
    )
    service, repo = _service(window)

    async def _run():
        return await service.analyze(
            job_id="j1",
            baseline_window=TimeWindow(start=date(2026, 3, 1), end=date(2026, 4, 30)),
            current_window=TimeWindow(start=date(2026, 5, 1), end=date(2026, 7, 9)),
            source_ids=[],
            min_confidence=0.75,
        )

    result = asyncio.run(_run())
    assert result is not None
    assert result.evolution_id.startswith("evol_")
    assert repo.saved_runs and repo.saved_runs[0].job_id == "j1"
    run = repo.saved_runs[0]
    assert run.base_job_version == 6
    assert run.status == "needs_review"
    assert run.change_count >= 1
    by_skill = {c.skill_id: c for c in run.changes}
    added = by_skill.get("s_new")
    assert added is not None and added.change_type == "added"
    assert added.evidence_ids == ("e_c_s_new",)
    assert added.source_posting_ids == ("raw_c_s_new",)
    assert 0 <= float(added.confidence) <= 1
    assert float(added.confidence) > 0.9
    assert "新增技能" in added.summary or "s_new" in added.summary


def test_service_approve_returns_applied_version() -> None:
    service, _repo = _service(
        _window(
            baseline_counts={"s_base": 100},
            current_counts={"s_base": 110},
            baseline_total=200,
            current_total=200,
        )
    )

    async def _run():
        return await service.approve(
            job_id="j1",
            evolution_id="evol_x",
            reviewer="reviewer_a",
            approved_change_ids=["evc_1"],
            rejected_change_ids=[],
            review_note="ok",
        )

    result = asyncio.run(_run())
    assert result.applied_job_version == 7
    assert result.status == "approved"


def test_service_rejects_not_ready_window_without_persisting() -> None:
    window = _window(
        baseline_counts={"s_base": 1},
        current_counts={"s_base": 1},
        baseline_total=1,
        current_total=1,
    )
    assert window.readiness is not None
    window = replace(
        window,
        readiness=EvolutionReadiness(
            ready=False,
            reason_codes=("baseline_sample_too_small",),
            selected_cohort=window.readiness.selected_cohort,
            baseline=window.readiness.baseline,
            current=window.readiness.current,
            linked_posting_count=2,
            missing_published_at_count=0,
        ),
    )
    service, repo = _service(window)

    async def _run() -> None:
        await service.analyze(
            job_id="j1",
            baseline_window=TimeWindow(start=date(2026, 3, 1), end=date(2026, 3, 31)),
            current_window=TimeWindow(start=date(2026, 4, 1), end=date(2026, 4, 30)),
            source_ids=[],
            min_confidence=0.75,
        )

    try:
        asyncio.run(_run())
    except JobEvolutionNotReadyError as error:
        assert error.readiness.reason_codes == ("baseline_sample_too_small",)
    else:
        raise AssertionError("expected JobEvolutionNotReadyError")
    assert repo.saved_runs == []
