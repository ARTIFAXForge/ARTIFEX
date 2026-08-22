"""新兴岗位发现算法、管线与评测指标的单测。"""

from __future__ import annotations

from artifex.discovery.cluster import cluster_listings, skill_similarity
from artifex.discovery.evaluate import coverage, member_precision, stability
from artifex.discovery.novelty import (
    build_field_signatures,
    cluster_novelty,
    cluster_required_skills,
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