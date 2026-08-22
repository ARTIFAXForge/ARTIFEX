"""新兴岗位发现算法、管线与评测指标的单测。"""

from __future__ import annotations

from artifex.discovery.cluster import cluster_listings, skill_similarity
from artifex.discovery.evaluate import coverage, member_precision, stability
from artifex.discovery.novelty import (
    build_field_signatures,
    build_pairwise_cooccurrence,
    cluster_novelty,
    cluster_pair_novelty,
    cluster_required_skills,
    combined_novelty,
    screen_novel_clusters,
)
from artifex.discovery.pipeline import run_discovery
from artifex.discovery.schema import JobListing, ListingSkill

FIELD = "IT"


def _listing(job_id: str, skill_names: list[str], *, field: str = FIELD) -> JobListing:
    return JobListing(
        job_id=job_id,
        job_version_id=f"v_{job_id}",
        name=job_id,
        field=field,
        skills=tuple(
            ListingSkill(
                skill_id=name,
                name=name,
                weight=1.0,
                requirement_type="required",
            )
            for name in skill_names
        ),
    )


ORDINARY_SKILLS = ["Python", "PostgreSQL", "Redis", "Docker"]
RAG_SKILLS = ["向量检索", "RAG", "提示工程", "评估基准", "多轮对话"]
SEC_SKILLS = ["提示注入", "安全审计", "对抗样本", "越权测试", "权限边界"]


def _fixture() -> tuple[JobListing, ...]:
    ordinary = tuple(
        _listing(f"o{i}", ORDINARY_SKILLS) for i in range(1, 6)
    )
    rag = tuple(
        _listing(f"r{i}", [*RAG_SKILLS[: i + 2], "模型微调", "重排序"][:5])
        for i in range(1, 4)
    )
    sec = tuple(
        _listing(f"s{i}", [*SEC_SKILLS[: i + 2], "数据脱敏", "风险评估"][:5])
        for i in range(1, 3)
    )
    return (*ordinary, *rag, *sec)


def test_build_field_signatures_uses_majority_skills() -> None:
    listings = _fixture()
    signatures = build_field_signatures(listings, signature_share=0.4)
    assert "Python" in signatures
    assert "PostgreSQL" in signatures
    assert "RAG" not in signatures
    assert "提示注入" not in signatures


def test_cluster_novelty_measures_coverage_of_signatures() -> None:
    signatures = frozenset({"Python", "PostgreSQL"})
    assert cluster_novelty(frozenset({"RAG", "向量检索"}), signatures) == 1.0
    assert cluster_novelty(frozenset({"Python", "RAG"}), signatures) == 0.5
    assert cluster_novelty(frozenset(), signatures) == 1.0


def test_similar_listings_cluster_together() -> None:
    a = _listing("a", ["Python", "PostgreSQL", "Redis"])
    b = _listing("b", ["Python", "PostgreSQL", "Docker"])
    c = _listing("c", ["RAG", "向量检索", "微调"])
    clusters = cluster_listings(
        (a, b, c),
        min_pair_similarity=0.12,
        title_ratio=0.35,
    )
    sizes = sorted(len(cluster) for cluster in clusters)
    assert sizes == [1, 2]


def test_screen_novel_clusters_drops_small_and_covered_themes() -> None:
    a1 = _listing("a1", ["Python", "PostgreSQL"])  # covered, cluster of 2
    a2 = _listing("a2", ["Python", "PostgreSQL"])
    b = _listing("b", ["RAG", "向量检索"])  # novel singleton
    listings = (a1, a2, b)
    signatures = build_field_signatures(listings, signature_share=0.4)
    clusters = cluster_listings(
        listings,
        min_pair_similarity=0.12,
        title_ratio=0.35,
    )
    kept = screen_novel_clusters(
        clusters,
        signatures,
        novelty_threshold=0.5,
        min_cluster_members=2,
    )
    assert kept == ()  # b 是大小为1的簇，被 min_cluster_members=2 过滤
    kept_low_bar = screen_novel_clusters(
        clusters,
        signatures,
        novelty_threshold=0.5,
        min_cluster_members=1,
    )
    member_ids = {
        member.job_id for cluster in kept_low_bar for member in cluster
    }
    assert member_ids == {"b"}


def test_run_discovery_flags_only_emerging_themes() -> None:
    result = run_discovery(_fixture())
    assert result.listed_count == 10
    assert result.novel_count == 5
    assert result.candidate_count == 2

    candidate_names = {candidate.name for candidate in result.candidates}
    assert "r1" in candidate_names
    assert "s1" in candidate_names

    ordinary_represented = any(
        member.job_id.startswith("o") for candidate in result.candidates for member in candidate.members
    )
    assert ordinary_represented is False

    rag_candidate = next(c for c in result.candidates if c.name == "r1")
    skill_names = {skill.name for skill in rag_candidate.skills}
    assert "RAG" in skill_names
    assert skill_names.isdisjoint({"Python", "PostgreSQL"})


def test_candidate_skill_aggregation_marks_majority_as_required() -> None:
    members = (
        _listing("x1", ["技能A", "技能B"]),
        _listing("x2", ["技能A", "技能C"]),
        _listing("x3", ["技能A", "技能D"]),
    )
    from artifex.discovery.define import _aggregate_skills

    skills = _aggregate_skills(members, min_members=1)
    skills_by_id = {skill.skill_id: skill for skill in skills}
    assert skills_by_id["技能A"].requirement_type == "required"
    assert skills_by_id["技能B"].requirement_type == "preferred"


def test_eval_metrics_on_golden_emerging_labels() -> None:
    result = run_discovery(_fixture())
    golden = {
        "o1": False,
        "o2": False,
        "o3": False,
        "o4": False,
        "o5": False,
        "r1": True,
        "r2": True,
        "r3": True,
        "s1": True,
        "s2": True,
    }
    assert member_precision(result.candidates, golden) == 1.0
    assert coverage(result.candidates, golden) == 1.0


def test_stability_between_equivalent_runs_is_maximal() -> None:
    first = run_discovery(_fixture())
    second = run_discovery(_fixture())
    assert stability(first.candidates, second.candidates) == 1.0
    assert stability(first.candidates, first.candidates) == 1.0


def test_skill_similarity_is_symmetric_and_bounded() -> None:
    a = _listing("a", ["Python", "PostgreSQL"])
    b = _listing("b", ["PostgreSQL", "Redis"])
    value = skill_similarity(a, b)
    assert 0 <= value <= 1
    assert skill_similarity(a, b) == skill_similarity(b, a)
    assert skill_similarity(a, a) == 1.0


def test_cluster_required_skills_unions_members() -> None:
    members = (
        _listing("a", ["Python", "PostgreSQL"]),
        _listing("b", ["PostgreSQL", "Redis"]),
    )
    assert cluster_required_skills(members) == frozenset(
        {"Python", "PostgreSQL", "Redis"}
    )


def test_build_pairwise_cooccurrence_counts_required_skill_pairs() -> None:
    listings = (
        _listing("a", ["Python", "PostgreSQL", "Redis"]),
        _listing("b", ["Python", "PostgreSQL"]),
        _listing("c", ["Python", "Docker"]),
    )
    cooc = build_pairwise_cooccurrence(listings)
    assert cooc[frozenset(("Python", "PostgreSQL"))] == 2
    assert cooc[frozenset(("Python", "Redis"))] == 1
    assert cooc[frozenset(("Python", "Docker"))] == 1
    # "Docker <-> PostgreSQL" 从未同现，走默认 0（不应出现在计数表里）
    assert cooc.get(frozenset(("Docker", "PostgreSQL")), 0) == 0


def test_cluster_pair_novelty_marks_never_cooccurred_combinations() -> None:
    # 语料里 Python/PostgreSQL/Redis/Docker 两两都已确立，但 "RAG<->Python" 从不同现
    listings = tuple(
        _listing(f"o{i}", ["Python", "PostgreSQL", "Redis", "Docker"])
        for i in range(1, 4)
    ) + (_listing("r1", ["RAG", "向量检索"]),)
    cooc = build_pairwise_cooccurrence(listings)

    # 主题只含常见技能：技能对内都能在语料中对应的共现记录里找到 → 组合新颖为 0（保守）
    common_cluster = (
        _listing("c1", ["Python", "PostgreSQL", "Docker"]),
        _listing("c2", ["Python", "PostgreSQL", "Docker"]),
    )
    assert cluster_pair_novelty(common_cluster, cooc) == 0.0

    # 深藏新兴主题用常见词的新组合（如 "Python+RAG"）→ 该技能对从未共现 → 组合新颖高
    deep_cluster = (
        _listing("d1", ["Python", "RAG"]),
        _listing("d2", ["RAG", "向量检索"]),
    )
    deep = cluster_pair_novelty(deep_cluster, cooc)
    assert deep > 0.0
    # 至少存在一对从未共现的组合（Python+RAG / PostgreSQL+RAG / …）
    assert deep >= 0.5


def test_combined_novelty_fuses_signals_and_degrades_to_coverage_at_zero_weight() -> None:
    assert combined_novelty(0.2, 1.0, weight=0.5) == 0.6
    # weight=0 退化为纯覆盖先验
    assert combined_novelty(0.2, 1.0, weight=0.0) == 0.2
    assert combined_novelty(0.9, 0.1, weight=0.5) == 0.5
    # weight<=0 一律退化；weight>=1 退化为纯组合新颖
    assert combined_novelty(0.7, 0.0, weight=-1.0) == 0.7
    assert combined_novelty(0.2, 0.9, weight=1.0) == 0.9
    assert combined_novelty(0.2, 0.9, weight=5.0) == 0.9


def test_cluster_pair_novelty_rejects_invalid_threshold_and_empty_theme() -> None:
    import pytest as _pytest

    cooc = build_pairwise_cooccurrence((_listing("a", ["Python", "PostgreSQL"]),))
    with _pytest.raises(ValueError):
        cluster_pair_novelty((_listing("b", ["Redis"]),), cooc, established_threshold=0)
    # 空技能/单技能主题：无技能对可判 → 组合新颖为 0（缺组合先验 = 不新，保守）
    assert cluster_pair_novelty((), cooc) == 0.0
    assert cluster_pair_novelty((_listing("c", ["Redis"]),), cooc) == 0.0


def test_fused_pipeline_recovers_emerging_theme_and_rejects_established() -> None:
    # 健壮的管线级回归：一个聚类得当的语料里，融合新颖度必须能
    #   (1) 把"已确立"的常规主题拒之门外（低新颖）；
    #   (2) 把"新兴主题"识别为候选（高新颖）。
    # 组合新颖的**机制**判别（常见词新组合、不误伤稳定主题）由
    # test_cluster_pair_novelty_* / test_combined_novelty_* 在函数级直接覆盖。
    ordinary = tuple(
        _listing(f"o{i}", ["Python", "PostgreSQL", "Redis", "Docker", "Linux"])
        for i in range(1, 6)
    )
    emerging = (
        _listing("e1", ["安全审计", "越权测试", "权限边界"]),
        _listing("e2", ["安全审计", "对抗样本", "权限边界"]),
        _listing("e3", ["越权测试", "提示注入", "权限边界"]),
    )
    listings = (*ordinary, *emerging)

    fused = run_discovery(listings, pair_novelty_weight=0.5)
    fused_names = {c.name for c in fused.candidates}

    # 新兴主题被识别，常规主题未被误判为候选
    assert "e1" in fused_names
    assert all(not n.startswith("o") for n in fused_names)