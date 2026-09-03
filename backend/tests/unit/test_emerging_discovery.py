"""新兴岗位发现算法、管线与评测指标的单测。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import artifex.discovery.cluster as cluster_module
import artifex.discovery.service as discovery_service_module
from artifex.discovery.cluster import (
    cluster_listings,
    cluster_similarity,
    skill_similarity,
)
from artifex.discovery.evaluate import coverage, member_precision, stability
from artifex.discovery.novelty import (
    build_field_signature_map,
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
from artifex.discovery.service import EmergingRoleService

FIELD = "IT"


def _listing(
    job_id: str,
    skill_names: list[str],
    *,
    field: str = FIELD,
    name: str | None = None,
    preferred_skill_names: list[str] | None = None,
    responsibilities: list[str] | None = None,
    application_scenarios: list[str] | None = None,
) -> JobListing:
    return JobListing(
        job_id=job_id,
        job_version_id=f"v_{job_id}",
        name=name if name is not None else job_id,
        field=field,
        skills=(
            tuple(
                ListingSkill(
                    skill_id=skill,
                    name=skill,
                    weight=1.0,
                    requirement_type="required",
                )
                for skill in skill_names
            )
            + tuple(
                ListingSkill(
                    skill_id=skill,
                    name=skill,
                    weight=1.0,
                    requirement_type="preferred",
                )
                for skill in preferred_skill_names or ()
            )
        ),
        responsibilities=tuple(responsibilities or ()),
        application_scenarios=tuple(application_scenarios or ()),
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
    # 空技能画像：无证据 != 新颖（旧行为返回 1.0 会让空画像岗位必过新颖阈值，
    # 是系统性误报源，已改为 0.0）
    assert cluster_novelty(frozenset(), signatures) == 0.0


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


def test_large_corpus_uses_bounded_skill_blocked_pair_candidates() -> None:
    listings = [
        _listing(f"job_{index:04d}", ["Python", f"skill_{index % 50}"])
        for index in range(1_000)
    ]

    pairs = cluster_module._candidate_pairs(listings)

    assert pairs
    assert len(pairs) <= len(listings) * cluster_module._MAX_PAIR_CANDIDATES
    assert len(pairs) < len(listings) * (len(listings) - 1) // 2


def test_large_corpus_unions_bounded_semantic_candidate_pairs() -> None:
    listings = [
        _listing(f"job_{index:04d}", [f"unique_skill_{index:04d}"])
        for index in range(cluster_module._EXACT_PAIR_LIMIT + 1)
    ]

    without_semantic = cluster_module._candidate_pairs(listings)
    with_semantic = cluster_module._candidate_pairs(
        listings,
        frozenset({("job_0000", "job_0512"), ("outside", "job_0000")}),
    )

    assert without_semantic == ()
    assert with_semantic == ((0, 512),)


def test_screen_novel_clusters_drops_small_and_covered_themes() -> None:
    a1 = _listing("a1", ["Python", "PostgreSQL"])  # covered, cluster of 2
    a2 = _listing("a2", ["Python", "PostgreSQL"])
    b = _listing("b", ["RAG", "向量检索"])  # novel singleton
    # 补足常规岗位让领域画像可建立（技能需出现 >= 4 次才入画像）：
    # 否则画像为空（冷启动），一切主题按"无参照系不报"处理
    filler = tuple(
        _listing(f"f{i}", ["Python", "PostgreSQL"]) for i in range(1, 3)
    )
    listings = (a1, a2, b, *filler)
    signatures = build_field_signatures(listings, signature_share=0.4)
    assert "Python" in signatures  # 画像已建立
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


def test_candidate_skill_aggregation_keeps_real_required_preferred_labels() -> None:
    # F035：必备 / 加分沿用成员岗位版本上的真实标注。此前按出现频次把低频的必备
    # 技能"降级"为加分，等于凭空捏造加分集合；只在成员里以 preferred 出现的技能
    # 才是候选的加分技能。
    members = (
        _listing("x1", ["技能A", "技能B"], preferred_skill_names=["技能E"]),
        _listing("x2", ["技能A", "技能C"], preferred_skill_names=["技能E"]),
        _listing("x3", ["技能A", "技能D"]),
    )
    from artifex.discovery.define import _aggregate_skills

    skills = _aggregate_skills(members, min_members=1)
    skills_by_id = {skill.skill_id: skill for skill in skills}
    assert skills_by_id["技能A"].requirement_type == "required"
    # 只出现 1 次（少于半数成员）的必备技能仍是必备，不因频次被降级。
    assert skills_by_id["技能B"].requirement_type == "required"
    assert skills_by_id["技能D"].requirement_type == "required"
    # 加分技能来自岗位版本上真实的 preferred 标注。
    assert skills_by_id["技能E"].requirement_type == "preferred"
    assert {
        skill.skill_id for skill in skills if skill.requirement_type == "preferred"
    } == {"技能E"}
    # 输出先必备后加分，同类内确定性排序。
    assert [skill.skill_id for skill in skills] == [
        "技能A",
        "技能B",
        "技能C",
        "技能D",
        "技能E",
    ]


def test_candidate_skill_aggregation_promotes_a_mixed_label_skill_to_required() -> None:
    # 同一技能在部分成员上是必备、在另一些成员上是加分：只要有成员把它标为必备，
    # 候选就按必备处理（宁可高估要求，不能把真实的必备说成加分）。
    members = (
        _listing("x1", ["技能A"], preferred_skill_names=["技能B"]),
        _listing("x2", [], preferred_skill_names=["技能A", "技能B"]),
        _listing("x3", [], preferred_skill_names=["技能A", "技能B"]),
    )
    from artifex.discovery.define import _aggregate_skills

    skills_by_id = {
        skill.skill_id: skill for skill in _aggregate_skills(members, min_members=1)
    }
    assert skills_by_id["技能A"].requirement_type == "required"
    assert skills_by_id["技能A"].member_count == 3
    assert skills_by_id["技能B"].requirement_type == "preferred"


def test_candidate_skills_ignore_requirement_types_outside_the_job_contract() -> None:
    # 岗位版本上只有 required / preferred 两种标注；其他取值（脏数据）一律不入画像。
    from artifex.discovery.define import _aggregate_skills

    members = (
        JobListing(
            job_id="x1",
            job_version_id="v_x1",
            name="x1",
            field=FIELD,
            skills=(
                ListingSkill(
                    skill_id="技能A",
                    name="技能A",
                    weight=1.0,
                    requirement_type="required",
                ),
                ListingSkill(
                    skill_id="技能未知",
                    name="技能未知",
                    weight=1.0,
                    requirement_type="nice_to_have",
                ),
            ),
        ),
    )

    assert [skill.skill_id for skill in _aggregate_skills(members, min_members=1)] == [
        "技能A"
    ]


def test_candidate_brief_aggregates_by_member_coverage_and_drops_blanks() -> None:
    # F034：核心职责 / 应用场景由成员岗位版本聚合。覆盖成员多的排前面，同覆盖度
    # 按首次出现顺序；大小写与空白差异视为同一条；空白条目丢弃。
    from artifex.discovery.define import _aggregate_brief

    members = (
        _listing(
            "m1",
            ["技能A"],
            responsibilities=["搭建 RAG 流水线", "  ", "维护向量索引"],
        ),
        _listing(
            "m2",
            ["技能A"],
            responsibilities=["评估回答质量", "搭建  rag   流水线"],
        ),
        _listing("m3", ["技能A"], responsibilities=["搭建 RAG 流水线"]),
    )

    assert _aggregate_brief(members, attribute="responsibilities", limit=8) == (
        "搭建 RAG 流水线",
        "维护向量索引",
        "评估回答质量",
    )


def test_candidate_brief_counts_a_repeated_item_once_per_member_and_caps() -> None:
    from artifex.discovery.define import (
        MAX_CANDIDATE_RESPONSIBILITIES,
        MAX_CANDIDATE_SCENARIOS,
        _aggregate_brief,
    )

    # 同一成员内重复的条目只记 1 次覆盖，不能靠自我重复挤掉别人。
    members = (
        _listing("m1", ["技能A"], responsibilities=["职责X", "职责X", "职责X"]),
        _listing("m2", ["技能A"], responsibilities=["职责Y"]),
        _listing("m3", ["技能A"], responsibilities=["职责Y"]),
    )
    assert _aggregate_brief(members, attribute="responsibilities", limit=8) == (
        "职责Y",
        "职责X",
    )

    # 与岗位工具一致的条数上限：职责 <= 8、场景 <= 5。
    wide = (
        _listing(
            "m1",
            ["技能A"],
            responsibilities=[f"职责{index}" for index in range(12)],
            application_scenarios=[f"场景{index}" for index in range(12)],
        ),
    )
    assert (
        len(
            _aggregate_brief(
                wide,
                attribute="responsibilities",
                limit=MAX_CANDIDATE_RESPONSIBILITIES,
            )
        )
        == 8
    )
    assert (
        len(
            _aggregate_brief(
                wide,
                attribute="application_scenarios",
                limit=MAX_CANDIDATE_SCENARIOS,
            )
        )
        == 5
    )


def test_pipeline_candidate_carries_core_responsibilities_and_scenarios() -> None:
    # F034：候选必须带齐岗位五要素里的核心职责与典型行业应用场景，
    # 而不只是名称 / 摘要 / 技能画像。
    ordinary = tuple(
        _listing(f"o{index}", ["Python", "PostgreSQL", "Redis", "Docker", "Linux"])
        for index in range(1, 6)
    )
    emerging = (
        _listing(
            "e1",
            ["安全审计", "越权测试", "权限边界"],
            responsibilities=["评估大模型应用的越权风险", "编写红队测试用例"],
            application_scenarios=["金融风控", "政务问答"],
        ),
        _listing(
            "e2",
            ["安全审计", "对抗样本", "权限边界"],
            responsibilities=["评估大模型应用的越权风险", "维护对抗样本库"],
            application_scenarios=["金融风控"],
        ),
        _listing(
            "e3",
            ["越权测试", "提示注入", "权限边界"],
            responsibilities=["评估大模型应用的越权风险"],
            application_scenarios=["金融风控", "医疗问诊"],
        ),
    )

    result = run_discovery((*ordinary, *emerging))

    candidate = next(c for c in result.candidates if c.name == "e1")
    assert candidate.core_responsibilities[0] == "评估大模型应用的越权风险"
    assert set(candidate.core_responsibilities) == {
        "评估大模型应用的越权风险",
        "编写红队测试用例",
        "维护对抗样本库",
    }
    assert candidate.application_scenarios[0] == "金融风控"
    assert set(candidate.application_scenarios) == {
        "金融风控",
        "政务问答",
        "医疗问诊",
    }


def test_candidate_brief_survives_run_record_and_detail_response() -> None:
    # F034：职责 / 场景必须一路透传到候选详情响应，不能在落库记录或 API 投影里蒸发。
    from artifex.api.routers.emerging_jobs import _candidate_detail_schema
    from artifex.discovery.service import build_run_record

    ordinary = tuple(
        _listing(f"o{index}", ["Python", "PostgreSQL", "Redis", "Docker", "Linux"])
        for index in range(1, 6)
    )
    emerging = (
        _listing(
            "e1",
            ["安全审计", "越权测试", "权限边界"],
            responsibilities=["评估大模型应用的越权风险"],
            application_scenarios=["金融风控"],
        ),
        _listing(
            "e2",
            ["安全审计", "对抗样本", "权限边界"],
            responsibilities=["评估大模型应用的越权风险"],
            application_scenarios=["金融风控"],
        ),
        _listing(
            "e3",
            ["越权测试", "提示注入", "权限边界"],
            responsibilities=["维护对抗样本库"],
            application_scenarios=["医疗问诊"],
        ),
    )

    record = build_run_record("ws_1", run_discovery((*ordinary, *emerging)))
    candidate_record = next(
        item for item in record.candidates if item.name == "e1"
    )
    assert candidate_record.core_responsibilities == (
        "评估大模型应用的越权风险",
        "维护对抗样本库",
    )
    assert candidate_record.application_scenarios == ("金融风控", "医疗问诊")

    service = EmergingRoleService(SimpleNamespace(), SimpleNamespace())
    detail = service._candidate_detail(candidate_record)
    payload = _candidate_detail_schema(detail).model_dump(mode="json")
    assert payload["core_responsibilities"] == [
        "评估大模型应用的越权风险",
        "维护对抗样本库",
    ]
    assert payload["application_scenarios"] == ["金融风控", "医疗问诊"]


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
    # 语料里 Python/PostgreSQL/Redis/Docker 两两都已确立，但 "RAG<->Python" 从不同现。
    # 注意：cooccurrence 的调用契约是与待评主题同批语料构建（生产 pipeline 即如此），
    # leave-one-out 扣除"主题成员自身的共现贡献"才有正确语义。
    listings = tuple(
        _listing(f"o{i}", ["Python", "PostgreSQL", "Redis", "Docker"])
        for i in range(1, 4)
    ) + (
        _listing("c1", ["Python", "PostgreSQL", "Docker"]),
        _listing("c2", ["Python", "PostgreSQL", "Docker"]),
        _listing("r1", ["RAG", "向量检索"]),
    )
    cooc = build_pairwise_cooccurrence(listings)

    # 常见技能组合的簇：对在主题外有充分共现（o 系列）→ 已确立 → 组合新颖为 0
    common_cluster = (
        _listing("c1", ["Python", "PostgreSQL", "Docker"]),
        _listing("c2", ["Python", "PostgreSQL", "Docker"]),
    )
    assert cluster_pair_novelty(common_cluster, cooc) == 0.0

    # 深藏新兴主题：成员共享"常见词的新组合"（RAG+向量检索），该对从未在语料
    # 共现 → 组合新颖高。注意判定单元是"被多数成员真实共现的技能对"——若成员
    # 间无共享技能对（仅共享单个技能），则无组合共识，返回 0（不报）。
    deep_cluster = (
        _listing("d1", ["Python", "RAG", "向量检索"]),
        _listing("d2", ["RAG", "向量检索", "评估基准"]),
    )
    deep = cluster_pair_novelty(deep_cluster, cooc)
    assert deep > 0.0
    # 至少存在一对从未共现的组合（RAG+向量检索 / 向量检索+Python / …）
    assert deep >= 0.5

    # 成员间无共享技能对（仅共享单个技能 RAG）→ 无组合共识 → 保守返回 0
    incoherent = (
        _listing("d1", ["Python", "RAG"]),
        _listing("d2", ["RAG", "向量检索"]),
    )
    assert cluster_pair_novelty(incoherent, cooc) == 0.0


def test_combined_novelty_fuses_signals_and_degrades_to_coverage_at_zero_weight() -> None:
    # max 融合：两类新兴的判别信号互补（跨领域组合型只有组合信号、新技能型主要
    # 靠覆盖信号），线性加权会让弱信号稀释强信号导致系统性漏检，故取强信号。
    assert combined_novelty(0.2, 1.0, weight=0.5) == 1.0
    # weight=0 退化为纯覆盖先验
    assert combined_novelty(0.2, 1.0, weight=0.0) == 0.2
    assert combined_novelty(0.9, 0.1, weight=0.5) == 0.9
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


# ---------------------------------------------------------------------------
# 1.3 版算法机制的回归锁定（防止回归到单连接/线性融合等旧行为）
# ---------------------------------------------------------------------------


def test_complete_linkage_blocks_chained_merges() -> None:
    # 链式陷阱：A~B、B~C 相似度达阈值，A~C 无技能交集（相似度 0）。
    # 单连接（连通分量）会链式合并成 {A,B,C}；完全连接必须保持 {A,B} 与 {C} 分离。
    a = _listing("a", ["Python", "PostgreSQL"])
    b = _listing("b", ["Python", "PostgreSQL", "Redis", "Docker"])
    c = _listing("c", ["Redis", "Docker"])
    clusters = cluster_listings(
        (a, b, c),
        min_pair_similarity=0.35,
        title_ratio=0.35,
    )
    member_sets = [frozenset(m.job_id for m in cluster) for cluster in clusters]
    assert len(clusters) == 2
    assert frozenset({"a", "b"}) in member_sets
    assert frozenset({"c"}) in member_sets


def test_title_similarity_alone_never_connects_disjoint_skills() -> None:
    # 乘法门控：标题完全相同但技能无交集 -> 综合相似度恒为 0，绝不连边。
    a = _listing("a", ["Python", "PostgreSQL"], name="数据平台工程师")
    b = _listing("b", ["威胁建模", "安全审计"], name="数据平台工程师")
    assert cluster_similarity(a, b, title_ratio=0.35) == 0.0
    # 极端标题权重下同样为 0（结构性阻断，不是数值巧合）
    assert cluster_similarity(a, b, title_ratio=100.0) == 0.0
    # 技能有交集时标题做乘法增强（增强后严格大于纯技能相似度）
    c = _listing("c", ["Python", "PostgreSQL"], name="数据平台工程师")
    d = _listing("d", ["Python", "PostgreSQL", "Redis"], name="数据平台工程狮")
    assert cluster_similarity(c, d, title_ratio=0.35) > skill_similarity(c, d)


def test_leave_one_out_external_cooccurrence_distinguishes_internal_pairs() -> None:
    # LOO 判别场景：主题核心对的语料共现全部/主要来自主题成员自身。
    # 不扣除内部贡献时 cooc>=2 会被判"已确立"（真新兴被自抵消漏检）；
    # 扣除后看外部证据：outside >= established_threshold 才算确立。
    members = (_listing("e1", ["X", "Y"]), _listing("e2", ["X", "Y"]))
    # 语料中仅这 2 条岗位共现 X-Y（零外部证据）-> 新颖
    cooc_internal_only = build_pairwise_cooccurrence(members)
    assert cluster_pair_novelty(members, cooc_internal_only) == 1.0
    # 补 1 条外部共现仍不足 threshold=2 -> 仍新颖
    cooc_ext1 = build_pairwise_cooccurrence(
        (*members, _listing("x1", ["X", "Y"]))
    )
    assert cluster_pair_novelty(members, cooc_ext1) == 1.0
    # 补 2 条外部共现 -> outside=2 达标 -> 已确立，组合新颖归零
    cooc_ext2 = build_pairwise_cooccurrence(
        (*members, _listing("x1", ["X", "Y"]), _listing("x2", ["X", "Y"]))
    )
    assert cluster_pair_novelty(members, cooc_ext2) == 0.0


def test_signature_pair_prior_treats_same_field_pairs_as_established() -> None:
    # 领域画像对先验：对双方同属某领域典型画像 -> 领域内常规组合直接判已确立，
    # 不依赖共现密度抽样；跨领域画像对/无画像对仍需外部共现证据。
    members = (
        _listing("m1", ["监控告警", "Kubernetes"]),
        _listing("m2", ["监控告警", "Kubernetes"]),
    )
    cooc = build_pairwise_cooccurrence(members)  # 无外部共现
    same_field_map = {
        "监控告警": frozenset({"运维"}),
        "Kubernetes": frozenset({"运维"}),
    }
    assert (
        cluster_pair_novelty(members, cooc, signature_map=same_field_map) == 0.0
    )
    # 无画像归属时同一主题只能靠外部共现判定 -> 新颖
    assert cluster_pair_novelty(members, cooc) == 1.0
    # 双方分属不同领域画像：不适用先验（跨领域组合正是新兴判别特征）
    cross_field_map = {
        "监控告警": frozenset({"运维"}),
        "Kubernetes": frozenset({"软件开发"}),
    }
    assert (
        cluster_pair_novelty(members, cooc, signature_map=cross_field_map) == 1.0
    )


def test_build_field_signature_map_assigns_fields_by_share_threshold() -> None:
    listings = tuple(
        _listing(f"o{i}", ["Python", "PostgreSQL"]) for i in range(1, 6)
    ) + (_listing("s1", ["威胁建模"]),)
    sig_map = build_field_signature_map(listings, signature_share=0.15)
    # IT 领域共 6 条 -> min_count = max(4, ceil(0.15*6)) = 4：
    # Python/PostgreSQL 各出现 5 次 -> 入画像；仅 1 次的技能不入任何画像
    assert sig_map["Python"] == frozenset({"IT"})
    assert sig_map["PostgreSQL"] == frozenset({"IT"})
    assert "威胁建模" not in sig_map


def test_cluster_novelty_with_empty_signatures_returns_zero() -> None:
    # 冷启动（领域画像为空）：没有参照系时不报（缺证据 != 新颖）。
    # 旧行为返回 1.0 会让小语料下全部主题被判新兴（系统性误报）。
    assert cluster_novelty(frozenset({"RAG", "向量检索"}), frozenset()) == 0.0


def test_conditional_refine_rescues_emerging_subcluster_from_diluted_mother() -> None:
    # 条件粗细分层的正向救回路径：常规与新兴混聚成一个母簇（5 条，规模达标），
    # 母簇新颖度被常规成员稀释（0.6 < 0.65）不过线 -> 高门槛细化把二者分开：
    # 新兴子簇独立评分过线被救回；常规子簇仍被拒。
    normal = tuple(
        _listing(f"n{i}", ["Python", "PostgreSQL"], name=f"报表开发员{i}")
        for i in range(1, 4)
    )
    emerging = (
        _listing("e1", ["Python", "PostgreSQL", "X1", "X2", "X3"], name="量子纠缠师"),
        _listing("e2", ["Python", "PostgreSQL", "X1", "X2", "X3"], name="量子干涉师"),
    )
    result = run_discovery((*normal, *emerging))

    assert result.candidate_count == 1
    member_ids = {m.job_id for m in result.candidates[0].members}
    assert member_ids == {"e1", "e2"}


def test_mature_sized_cluster_is_capped_by_max_cluster_members() -> None:
    # 成熟规模上限：6 条互相高度相似的新技能岗位聚成大簇，即使融合新颖度
    # 高也不属"新兴发现"范畴（应由领域字典收录），必须被规模上限拒绝。
    mature = tuple(_listing(f"m{i}", ["X1", "X2", "X3"]) for i in range(1, 7))
    normal = tuple(
        _listing(f"n{i}", ["Python", "PostgreSQL"]) for i in range(1, 11)
    )
    # signature_share=0.5：画像门槛提到 8 次，确保新技能 X* 不入画像
    # （否则 X* 出现 6 次会自证常规，测不到规模上限这条拒绝路径）
    result = run_discovery((*mature, *normal), signature_share=0.5)

    member_ids = {
        m.job_id for c in result.candidates for m in c.members
    }
    assert member_ids == set()


def test_service_releases_read_transaction_before_pairwise_analysis(
    monkeypatch,
) -> None:
    session = SimpleNamespace(
        info={"artifex_workspace_id": "ws_1"},
        rollback=AsyncMock(),
    )
    repository = SimpleNamespace(
        list_listings=AsyncMock(return_value=_fixture()),
        list_skill_demand_trends=AsyncMock(return_value=None),
        add_run=AsyncMock(),
        flush=AsyncMock(),
    )
    result = run_discovery(_fixture())

    def guarded_discovery(*args, **kwargs):
        assert session.rollback.await_count == 1
        return result

    monkeypatch.setattr(discovery_service_module, "run_discovery", guarded_discovery)

    analyzed = asyncio.run(EmergingRoleService(repository, session).analyze())

    assert analyzed.discovery_run_id
    session.rollback.assert_awaited_once_with()
    repository.add_run.assert_awaited_once()
