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


# —— 安全边界：旧审批入口不得改写 JobVersion ——


def test_legacy_approval_cannot_mutate_job_versions() -> None:
    import asyncio

    import pytest

    from artifex.storage.postgres.evolution import JobEvolutionRepository

    repository = JobEvolutionRepository(object())  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match="legacy evolution approval is disabled"):
        asyncio.run(
            repository.approve(
                job_id="job_1",
                evolution_id="evol_1",
                reviewer="reviewer",
                approved_change_ids=["change_1"],
                rejected_change_ids=[],
                review_note=None,
            )
        )
