"""动态能力信号（discovery.dynamic）与管线接入的单测。

用合成时间数据验证：1) 技能需求增长的分类（added/removed/strengthened/weakened）；
2) ``growing_share`` 能把"核心技能需求上升"的真新兴与"主流/稳定需求"岗位分开；
3) 管线在不传时间趋势时信号中性（不破坏既有静态判定），传入时才填充动态字段。
"""

from __future__ import annotations

from artifex.discovery.dynamic import (
    MIN_DYNAMIC_SAMPLE,
    build_growth_map,
    classify_skill_growth,
    cluster_dynamism,
)
from artifex.discovery.pipeline import run_discovery
from artifex.discovery.schema import JobListing, ListingSkill

FIELD = "IT"


def _listing(job_id: str, skills: list[str], *, name: str | None = None) -> JobListing:
    return JobListing(
        job_id=job_id,
        job_version_id=f"v_{job_id}",
        name=name if name is not None else job_id,
        field=FIELD,
        skills=tuple(
            ListingSkill(skill_id=s, name=s, weight=1.0, requirement_type="required")
            for s in skills
        ),
    )


def test_classify_skill_growth_four_directions() -> None:
    # added：早期几乎不出现，近期显著出现
    added = classify_skill_growth(
        "new_k", early_count=1, recent_count=20, early_total=100, recent_total=100
    )
    assert added.change_type == "added"
    assert added.growing is True
    # removed：早期常见，近期消失
    removed = classify_skill_growth(
        "old_k", early_count=20, recent_count=0, early_total=100, recent_total=100
    )
    assert removed.change_type == "removed"
    assert removed.growing is False
    # strengthened：两期都显著在场，近期占比显著更高
    strengthened = classify_skill_growth(
        "up_k", early_count=18, recent_count=40, early_total=100, recent_total=100
    )
    assert strengthened.change_type == "strengthened"
    assert strengthened.growing is True
    # stable：占比大致稳定 -> 无显著变化
    stable = classify_skill_growth(
        "flat_k", early_count=20, recent_count=21, early_total=100, recent_total=100
    )
    assert stable.change_type is None
    assert stable.growing is False


def test_growing_share_separates_growing_role_from_mainstream() -> None:
    # 早期/近期窗口规模一致，便于直观对比
    early_total = recent_total = 100
    # 场景A（真新兴）：核心技能需求普遍上升（added/strengthened）
    growing_map = build_growth_map(
        {"robot_k": 1, "learning_k": 5, "generic": 40},
        {"robot_k": 20, "learning_k": 25, "generic": 41},
        early_total=early_total,
        recent_total=recent_total,
    )
    growing_role = cluster_dynamism(frozenset({"robot_k", "learning_k", "generic"}), growing_map)
    assert growing_role.sample_is_available is True
    assert growing_role.growing_share >= 0.6  # robot/learning 上升

    # 场景B（主流/稳定）：核心技能为市场常备、需求稳定或下降
    stable_map = build_growth_map(
        {"java": 40, "sql": 35, "linux": 30},
        {"java": 38, "sql": 34, "linux": 29},
        early_total=early_total,
        recent_total=recent_total,
    )
    mainstream = cluster_dynamism(frozenset({"java", "sql", "linux"}), stable_map)
    assert mainstream.sample_is_available is True
    assert mainstream.growing_share < growing_role.growing_share

    # 场景C：无时间数据 -> 信号中性（不参与判定）
    empty = cluster_dynamism(frozenset({"java"}), {})
    assert empty.sample_is_available is False
    assert empty.growing_share == 0.0
    assert empty.evaluated_skills == 0


def test_cluster_dynamism_requires_min_sample_to_claim_evidence() -> None:
    """样本不足（< MIN_DYNAMIC_SAMPLE 个核心技能有趋势数据）时动态信号中性。

    防止把 1 个技能的趋势噪音当成"该角色动态稳定/萎缩"的可操作证据——真实
    小语料常因近期窗口覆盖面偏移而让单技能呈现下降。
    """
    early_total = recent_total = 100
    # 只有一个核心技能有趋势数据（即便它上升）
    sparse = build_growth_map(
        {"only_k": 1},
        {"only_k": 25},
        early_total=early_total,
        recent_total=recent_total,
    )
    low = cluster_dynamism(frozenset({"only_k", "no_data", "no_data2"}), sparse)
    assert low.evaluated_skills == 1
    assert low.sample_is_available is False  # 样本不足 -> 中性
    assert low.growing_share == 0.0

    # 有 MIN_DYNAMIC_SAMPLE 个技能的趋势证据时才算有动态依据
    assert MIN_DYNAMIC_SAMPLE == 2
    enough = build_growth_map(
        {"g1": 1, "g2": 0, "g3": 20},
        {"g1": 20, "g2": 15, "g3": 22},
        early_total=early_total,
        recent_total=recent_total,
    )
    ok = cluster_dynamism(frozenset({"g1", "g2", "g3"}), enough)
    assert ok.evaluated_skills == 3
    assert ok.sample_is_available is True
    assert ok.growing_share > 0.5


def test_pipeline_dynamism_neutral_without_trends() -> None:
    # 不传 skill_trends：候选动态字段保持默认（0/False），不改变既有结果
    normal = tuple(_listing(f"o{i}", ["Python", "PostgreSQL"]) for i in range(1, 5))
    emerging = (
        _listing("e1", ["RAG", "向量检索", "提示工程"], name="rag"),
        _listing("e2", ["RAG", "向量检索", "评估基准"], name="rag2"),
    )
    result = run_discovery((*normal, *emerging))
    assert result.candidate_count >= 1
    for candidate in result.candidates:
        assert candidate.growing_share == 0.0
        assert candidate.dynamic_evaluated_skills == 0
        assert candidate.dynamic_sample_available is False


def test_pipeline_populates_dynamism_with_trends() -> None:
    normal = tuple(_listing(f"o{i}", ["Python", "PostgreSQL", "Redis"]) for i in range(1, 5))
    emerging = (
        _listing("e1", ["RAG", "向量检索", "提示工程"], name="rag1"),
        _listing("e2", ["RAG", "向量检索", "多轮对话"], name="rag2"),
    )
    trends = build_growth_map(
        {"Python": 20, "PostgreSQL": 15, "Redis": 12, "RAG": 1, "向量检索": 0},
        {"Python": 19, "PostgreSQL": 14, "Redis": 11, "RAG": 18, "向量检索": 14},
        early_total=40,
        recent_total=60,
    )
    baseline = run_discovery((*normal, *emerging))
    dynamic = run_discovery((*normal, *emerging), skill_trends=trends)
    # 动态信号只填充字段，不改变候选数量/成员
    assert dynamic.candidate_count == baseline.candidate_count
    rag_candidate = next(
        c for c in dynamic.candidates if c.name in {"rag1", "rag2"} or "RAG" in {s.name for s in c.skills}
    )
    assert rag_candidate.growing_share > 0.0
    assert rag_candidate.dynamic_sample_available is True