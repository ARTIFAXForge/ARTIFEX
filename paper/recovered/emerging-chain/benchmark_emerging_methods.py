"""新兴岗位发现方法族横向对比评测（版 3 —— 去泄漏/公平版）。

v2 的问题：数据构造把"新兴"与"新技能(NEW_SKILLS)+晚批次"做了直接绑定，导致任何使用
新词或时间信号的方法（新鲜技能占比、时间新鲜、突发、外部词典、画像×时间、融合）全部
AUC=1.0，而真正需要判别的 ARTIFEX 覆盖先验被低估。这样的对比无法回答"哪个方法真的好"。

v3 重构数据以消除这种"题目暗示"：
1. 新兴不再是"必然新词 + 必然首见最晚"：
   a) 假阳性陷阱（稳定采用新技术的成熟岗位，is_emerging=False）：用到 NEW_SKILLS、
      且晚批次、但技能对(组合)是已被确立的、时间上是"持续存在"而非"激增"。
   b) 假阴性来源（深藏新兴，is_emerging=True）：真正的新兴角色靠"常见词的**新组合**"
      （技能对历史从未共现）+ 稀疏出现 + 最近激增来标识，其组成技能基本全是常见词。
   c) 时间戳 batch_of_skill（技能全局首见批次）与"主题是否最近蓬勃"解耦：
      深藏新兴用到的常见词往往早已在常见主题中首见 → 按技能首见批次并不"新"。
2. "新技能是否等于新兴"不再成立：NEW_SKILLS 可同时出现在新兴与常见(含稳定陷阱)主题中。

语义一致：field 是有限的"已定义领域"（对照 OccupationField）；主题由其岗位成员组成；
ARTIFEX 式"领域多数派画像覆盖先验"保持原实现（novelty.py 的 1-覆盖比），绝不为其打补丁。

方法出处：均为"可离线复现的等价信号近似"，非精确复刻原文实现（见 SOURCES）。

运行：在 backend 下  uv run python tools/benchmark_emerging_methods.py
输出：多随机 seed 的平均指标(PR-AUC/P@k/R@k)、按陷阱分组的判别说明，写入
      evaluation/emerging_methods_benchmark.json
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations
import json
import math
import random
from pathlib import Path
from typing import Callable

FIELDS = ["软件开发", "数据", "运维", "安全", "测试", "产品经理"]

# 常见技能池：按领域初始化（一个技能可属于多领域）
COMMON_SKILLS = {
    "软件开发": ["Python", "Java", "SQL", "Git", "Docker", "Kubernetes", "REST", "微服务"],
    "数据": ["Python", "SQL", "数据建模", "OLAP", "ETL", "指标体系", "A/B实验", "报表可视化"],
    "运维": ["Linux", "Docker", "Kubernetes", "CI/CD", "监控告警", "SQL", "自动化脚本", "发布管理"],
    "安全": ["渗透测试", "安全审计", "漏洞分析", "安全编码", "合规", "应急响应", "威胁建模"],
    "测试": ["测试自动化", "接口测试", "用例设计", "质量度量", "Python", "缺陷管理", "性能测试"],
    "产品经理": ["需求分析", "竞品分析", "原型设计", "数据指标", "项目推进", "用户研究", "PRD"],
}
ALL_COMMON = sorted({s for ss in COMMON_SKILLS.values() for s in ss})

# 新技能池（在 v2 中=新兴专属；v3 中同时出现在是否新兴两类主题，不再是新兴判据）
NEW_SKILLS = [
    "大模型微调", "RAG", "提示工程", "评估基准", "向量检索", "Agent编排",
    "隐私计算", "联邦学习", "全链路压测", "混沌工程", "数据血缘", "实时计算",
]


@dataclass(frozen=True)
class EJob:
    jid: str
    field: str
    skills: frozenset[str]
    first_seen: int


@dataclass(frozen=True)
class ETheme:
    tid: str
    field: str
    members: tuple[EJob, ...]
    is_emerging: bool
    kind: str  # normal_common | stable_trap | deep_emerging


def _pairs(skills: set[str]) -> set[tuple[str, str]]:
    return {tuple(sorted(p)) for p in combinations(sorted(skills), 2)}


def complete_signature(themes):
    """(ARTIFEX 式) 领域多数派技能画像：出现占比>=share 的必需技能并集。"""
    counter: dict[str, Counter] = defaultdict(Counter)
    size: dict[str, int] = defaultdict(int)
    for theme in themes:
        for m in theme.members:
            counter[m.field].update(m.skills)
            size[m.field] += 1
    sig = set()
    for f, cnt in counter.items():
        s = size[f]
        if s <= 0:
            continue
        min_count = max(2, math.ceil(0.4 * s))
        sig.update(x for x, c in cnt.items() if c >= min_count)
    return frozenset(sig)


def make_dataset(
    seed: int,
    *,
    n_trap: int = 2,
    n_emerging: int = 3,
    n_batches: int = 6,
) -> tuple[list[ETheme], dict[str, bool], dict[str, int], dict[str, str]]:
    """构造去泄漏数据集。

    含四类主题（用真实信号而非题目暗示区分）：
    - normal_common(G=False)：经典常见，主领域密集、出现早/平铺、体量大。部分会用极少
      NEW_SKILLS（"已平稳吸收新技术的成熟岗位"）。
    - stable_trap(G=False, 假阳性陷阱)：成熟岗位刚稳定采用新技术 → 用 NEW_SKILLS + 晚批次，
      但技能对已确立(在陷阱之间互现/与常见技能组合成熟)、时间上"持续存在"而非激增。
    - deep_emerging(G=True, 假阴性来源/深藏新兴)：常见词新组合 + 稀疏 + 最近激增；多数技能
      是常见词；core 技能对在既有语料中从未共现。

    返回 (themes, golden, batch_of_skill, theme_types)；
    batch_of_skill=技能全局首见批次（由真实出现派生），与主题"是否最近激增"解耦。
    """
    rng = random.Random(seed)
    themes: list[ETheme] = []
    golden: dict[str, bool] = {}
    types: dict[str, str] = {}
    established_pairs: set[tuple[str, str]] = set()  # 已在既有语料(前主题)确立的技能对
    seq = 0

    def job(field: str, skills: set[str], batch: int) -> EJob:
        nonlocal seq
        seq += 1
        return EJob(f"job{seq}", field, frozenset(skills), batch)

    def theme(tid: str, field: str, members, emerging: bool, kind: str) -> None:
        themes.append(ETheme(tid, field, tuple(members), emerging, kind))
        golden[tid] = emerging
        types[tid] = kind

    # ---------- 1) 经典常见主题（假阴性锚点：技能对须在语料中跨主题确立）----------
    # 只在前 3 个领域生成，每个领域 2 个主题、共享同一"成熟内核" seed——这样内核里的技能对
    # 会同时出现在该领域两个主题中 → 对"组合新颖(leave-one-out)"而言成为"已确立组合"，
    # 常见主题不会被误判为组合新颖；部分成熟岗位吸收 1 项 NEW_SKILL（缩影"新技能≠新兴"）。
    common_fields = FIELDS[:3]
    for f in common_fields:
        pool = list(COMMON_SKILLS[f])
        seed_skills = set(rng.sample(pool, k=rng.randint(4, 5)))
        if rng.random() < 0.5:
            seed_skills.add(rng.choice(NEW_SKILLS))
        extra_pool = [s for s in pool if s not in seed_skills]
        for t in range(2):  # 每领域 2 主题，共享该领域成熟内核
            members = []
            for _ in range(rng.randint(6, 8)):
                skills = set(seed_skills)
                if extra_pool and rng.random() < 0.5:  # 少量成员级 jitter
                    skills.add(rng.choice(extra_pool))
                members.append(job(f, skills, rng.randint(0, 3)))  # 早期稳定出现
            theme(f"common_{f}_{t}", f, members, False, "normal_common")
        established_pairs |= _pairs(seed_skills)  # 内核技能对确立（同领域两主题共享）

    # ---------- 2) 稳定陷阱（假阳性）：成熟角色刚稳定采用新技术 ----------
    # 晚批次但平铺(持续存在，非激增)；两个陷阱共享同一 base → 其技能对在语料中确立，
    # 因而对"组合新颖"不新；但其 NEW_SKILLS 不在常见画像/外部词典 → 专骗"新词/词典/首见批次"
    # 类方法。is_emerging=False（应不被判为新兴）。
    trap_common = rng.sample(ALL_COMMON, k=5)
    trap_novel = rng.sample(NEW_SKILLS, k=4)
    trap_base = set(rng.sample(trap_common, k=3)) | set(rng.sample(trap_novel, k=3))
    for t in range(n_trap):
        field = rng.choice(FIELDS)
        members = []
        for _ in range(rng.randint(5, 6)):
            skills = set(trap_base)
            members.append(job(field, skills, rng.randint(3, 5)))  # 晚但平铺
        theme(f"trap{t}", field, members, False, "stable_trap")
    established_pairs |= _pairs(trap_base)

    # ---------- 3) 深藏新兴（假阴性来源）：常见词 = 新组合 ----------
    # 保证每个深藏新兴主题有 ≥ratio 的技能对在既有语料中从未共现（组合新颖为真信号）；
    # 组成技能大多数是常见词（不是词典外新词）；出现稀疏 + 最近激增；成员带轻微变化而非完美内聚。
    deep_made_pairs: set[tuple[str, str]] = set()
    for t in range(n_emerging):
        field = rng.choice(FIELDS)
        chosen = None
        for _ in range(120):
            k = rng.randint(3, 5)
            core = set(rng.sample(ALL_COMMON, k=k))
            if rng.random() < 0.4:
                core.add(rng.choice(NEW_SKILLS))
            pairs = _pairs(core)
            novel = pairs - established_pairs - deep_made_pairs
            if len(core) >= 3 and novel and len(novel) / len(pairs) >= 0.6:
                chosen = core
                break
        assert chosen is not None, f"seed={seed}: 未能构造组合新颖的深藏新兴主题"
        core = chosen
        members = []
        for _ in range(rng.randint(2, 3)):  # 稀疏出现
            skills = set(core)
            if rng.random() < 0.4:  # 轻微成员级变化，避免完美内聚被密度法占便宜
                k2 = rng.randint(3, len(core))
                skills = set(rng.sample(list(core), k=k2))
            members.append(job(field, skills, rng.choice([5, 5, 5, 5, 4])))  # 最近激增
        theme(f"emg{t}", field, members, True, "deep_emerging")
        deep_made_pairs |= _pairs(core)
        established_pairs |= _pairs(core)  # 供后续深藏新兴避免复用 → 维持彼此互异的组合

    # 技能全局首见批次：min 该技能在真实岗位中的首见批次（与"主题最近激增"解耦）
    batch_of_skill: dict[str, int] = {}
    for th in themes:
        for m in th.members:
            for s in m.skills:
                batch_of_skill.setdefault(s, m.first_seen)
                batch_of_skill[s] = min(batch_of_skill[s], m.first_seen)

    return themes, golden, batch_of_skill, types


# ---- 方法族 ----

def _union(members) -> set[str]:
    return set().union(*[m.skills for m in members]) if members else set()


def m_artifex(themes, golden, batch_of_skill):
    """M-ARTIFEX：领域多数派画像覆盖先验（当前项目 novelty.py 1-覆盖比，原实现）。"""
    sig = complete_signature(themes)
    return {
        t.tid: (1.0 if (req := _union(t.members)) == set() else 1 - len(req & sig) / len(req))
        for t in themes
    }


def m_novel_skill_share(themes, golden, batch_of_skill):
    """M-新鲜技能占比：主题技能中不属于"常见主题画像"的占比。
    出处：Lightcast 持续技能库/IMF 新技能识别（新技能"rarely requested initially"）。
    仅用常见(is_emerging=False)主题统计画像，排除新兴自引用。"""
    sig = complete_signature([t for t in themes if t.kind == "normal_common"])
    out = {}
    for t in themes:
        mem = _union(t.members)
        if mem:
            out[t.tid] = len(mem - sig) / len(mem)
        else:
            out[t.tid] = 0.0
    return out


def m_low_frequency_novelty(themes, golden, batch_of_skill):
    """M-低频新颖（密度/文档稀有度）：技能跨主题出现越少越新，用常见主题基准校准。
    出处：Pimentel et al.(2014) 综述中基于密度的异常/新颖检测(scikit-learn LOF/IF)。"""
    skill_doc: Counter = Counter()
    for t in themes:
        for m in t.members:
            skill_doc.update(m.skills)
    common_docs = [
        skill_doc[s]
        for t in themes if t.kind == "normal_common"
        for m in t.members for s in m.skills
    ]
    baseline = max(sorted(common_docs)[len(common_docs) // 2] if common_docs else 1, 1)
    out = {}
    for t in themes:
        mem = _union(t.members)
        if not mem:
            out[t.tid] = 0.0
            continue
        avg = sum(skill_doc[s] for s in mem) / len(mem)
        out[t.tid] = 1.0 - min(1.0, avg / baseline)
    return out


def m_temporal_recency(themes, golden, batch_of_skill):
    """M-时间新鲜(技能首见批次)：主题技能**全局首见批次**均值归一。
    出处：Kleinberg2002 时间突发/ILO NEOI 时间维度。
    设计要点：深藏新兴用常见词首见早 → 该信号应无法识别它们（与"主题最近激增"解耦）。"""
    maxb = max(batch_of_skill.values(), default=0) or 1
    out = {}
    for t in themes:
        mem = _union(t.members)
        if not mem:
            out[t.tid] = 0.0
            continue
        out[t.tid] = min(1.0, sum(batch_of_skill.get(s, 0) for s in mem) / len(mem) / maxb)
    return out


def m_signature_weighted_temporal(themes, golden, batch_of_skill, *, w_sig=0.5):
    """M-画像×时间加权：少被覆盖 + 技能首见晚。"""
    sig_s = m_artifex(themes, golden, batch_of_skill)
    time_s = m_temporal_recency(themes, golden, batch_of_skill)
    return {t: w_sig * sig_s.get(t, 0) + (1 - w_sig) * time_s.get(t, 0) for t in sig_s}


def m_coherence_small(themes, golden, batch_of_skill):
    """M-簇自洽+体量（密度式，无外部先验）。
    出处：HDBSCAN 密度聚类(ILO NEOI)；Rawat 2026 EDI 中"新兴簇=低密度但自洽噪声"。
    注意：无先验，会在"主领域大簇"与"晚出现的稳定簇"上误判。"""
    out = {}
    for t in themes:
        if len(t.members) <= 1:
            out[t.tid] = 0.5
            continue
        mems = [set(m.skills) for m in t.members]
        j = 0.0
        for i in range(len(mems)):
            for k in range(i + 1, len(mems)):
                u = len(mems[i] | mems[k])
                j += (len(mems[i] & mems[k]) / u) if u else 0.0
        pairs = len(mems) * (len(mems) - 1) / 2
        mean_j = j / pairs if pairs else 0.0
        small = 1 / max(len(mems), 2)
        out[t.tid] = mean_j * (0.5 + 0.5 * small)
    return out


def m_burst(themes, golden, batch_of_skill, *, cutoff=0.7):
    """M-突发：主题成员落在"全局最晚批次窗口"的比例。
    出处：Kleinberg2002 burst；Ghaemmaghami2023 新兴技术词 burst+DL。
    局限：只做"晚"不分"增长形态"，稳定陷阱(晚但平铺)也会被判为突发。"""
    maxb = max((m.first_seen for t in themes for m in t.members), default=0)
    late_thr = round(cutoff * maxb)
    out = {}
    for t in themes:
        if not t.members:
            out[t.tid] = 0.0
            continue
        late = sum(1 for m in t.members if m.first_seen >= late_thr)
        out[t.tid] = late / len(t.members)
    return out


def m_pair_novelty(themes, golden, batch_of_skill):
    """M-组合新颖(技能对共现, leave-one-out)：主题内技能对在全语料其它主题中从未共现的占比。
    出处：OECD/JSA 技能关系网络；SkiLLens 实体链接/共现；Pimentel 组合新颖(novel combination)。
    反陷阱核心：识别"常见词新组合"的深藏新兴，同时不会把"新技术已确立组合"的稳定陷阱判新。"""
    theme_pairs = {t.tid: _pairs(_union(t.members)) for t in themes}
    global_cnt: Counter = Counter()
    for ps in theme_pairs.values():
        global_cnt.update(ps)
    out = {}
    for t in themes:
        ps = theme_pairs[t.tid]
        if not ps:
            out[t.tid] = 0.0
            continue
        # leave-one-out：主题内某技能对若全局计数>=2，则必在其它主题出现(视为已确立)
        novel = sum(1 for p in ps if global_cnt[p] < 2)
        out[t.tid] = novel / len(ps)
    return out


def m_growth_surge(themes, golden, batch_of_skill):
    """M-增长斜率(最近激增)：主题在其自身最新批处的集中度 vs 前一档。
    出处：IMF 新技能增长/Ghaemmaghami2023 斜率；对 Kleinberg burst 的形态细化。
    区分"最近蓬勃" vs "晚但平铺(稳定陷阱)"。"""
    out = {}
    for t in themes:
        if not t.members:
            out[t.tid] = 0.0
            continue
        ts = [m.first_seen for m in t.members]
        tmax = max(ts)
        n = len(ts)
        spike = sum(1 for x in ts if x == tmax) / n
        recent = sum(1 for x in ts if x >= tmax - 1) / n
        out[t.tid] = min(1.0, max(0.0, 2 * spike - recent))
    return out


def m_official_taxonomy(themes, golden, batch_of_skill):
    """M-外部词典参照：主题技能不被"全球常见技能词典"覆盖的比例。
    出处：ESCO/Lightcast/O*NET taxonomy 参照(ILO NEOI 用 NOC/ROC 对照；SkiLLens 用 ESCO。
    局限：词典是封闭的，本体外新词全被判新 → 会把"稳定采用新技术"的成熟岗位误判为新兴。"""
    global_dict = set(ALL_COMMON)
    out = {}
    for t in themes:
        mem = _union(t.members)
        if not mem:
            out[t.tid] = 1.0
            continue
        out[t.tid] = 1 - len(mem & global_dict) / len(mem)
    return out


def m_ensembled(themes, golden, batch_of_skill, *, w_sig=0.2, w_time=0.15, w_coh=0.25, w_pair=0.3, w_surge=0.1):
    """M-融合EN(最佳实践)：画像覆盖 + 技能首见时间 + 簇自洽 + 组合新颖 + 增长激增。"""
    a = m_artifex(themes, golden, batch_of_skill)
    b = m_temporal_recency(themes, golden, batch_of_skill)
    c = m_coherence_small(themes, golden, batch_of_skill)
    d = m_pair_novelty(themes, golden, batch_of_skill)
    e = m_growth_surge(themes, golden, batch_of_skill)
    return {
        t: (w_sig * a.get(t, 0) + w_time * b.get(t, 0) + w_coh * c.get(t, 0)
            + w_pair * d.get(t, 0) + w_surge * e.get(t, 0))
        for t in a
    }


METHODS: dict[str, Callable] = {
    "M-ARTIFEX 领域多数派画像(现实现)": m_artifex,
    "M-新鲜技能占比(Lightcast/IMF方向)": m_novel_skill_share,
    "M-低频新颖(密度/LOF方向)": m_low_frequency_novelty,
    "M-时间新鲜(技能首见批次)": m_temporal_recency,
    "M-画像×时间加权": m_signature_weighted_temporal,
    "M-簇自洽+体量(HDBSCAN/EDI方向)": m_coherence_small,
    "M-突发(Kleinberg/Ghaemmaghami方向)": m_burst,
    "M-外部词典参照(ESCO/Lightcast-taxonomy方向)": m_official_taxonomy,
    "M-组合新颖(技能对共现/OECD-JSA·SkiLLens方向)": m_pair_novelty,
    "M-增长斜率/最近激增(IMF/Ghaemmaghami方向)": m_growth_surge,
    "M-融合EN(画像+时间+自洽+组合+激增)": m_ensembled,
}

# 公开出处映射（仅覆盖用户提供的真实文献/组织清单；均为"可离线复现的等价信号近似"）
SOURCES = {
    "M-ARTIFEX 领域多数派画像(现实现)": "ARTIFEX 现实现：频次先验的领域多数派画像覆盖(novelty.py)",
    "M-新鲜技能占比(Lightcast/IMF方向)": "Lightcast 持续技能库 / IMF 新技能识别(rarely requested initially) 的等价近似",
    "M-低频新颖(密度/LOF方向)": "Pimentel et al.(2014) novelty taxonomy 中基于密度/稀有度的新颖检测",
    "M-时间新鲜(技能首见批次)": "Kleinberg(2002) burst 时间突发 / ILO NEOI 时间维度 的等价近似",
    "M-画像×时间加权": "NEO / AAAI2021 以既有知识体系相对位置+时间演化识别新兴职业的方向",
    "M-簇自洽+体量(HDBSCAN/EDI方向)": "HDBSCAN 密度聚类(ILO NEOI)；Rawat EDI/EOS 2026 新兴簇低密度自洽",
    "M-突发(Kleinberg/Ghaemmaghami方向)": "Kleinberg(2002) burst；Ghaemmaghami et al.(2023) 新兴技术词 burst+DL",
    "M-外部词典参照(ESCO/Lightcast-taxonomy方向)": "ESCO / Lightcast / O*NET 外部 taxonomy(ILO NEOI 用 NOC/ROC 对照；SkiLLens 用 ESCO)",
    "M-组合新颖(技能对共现/OECD-JSA·SkiLLens方向)": "OECD / JSA 技能关系网络；SkiLLens(EACL2026) 实体链接/共现；Pimentel(2014) 组合新颖",
    "M-增长斜率/最近激增(IMF/Ghaemmaghami方向)": "IMF 新技能增长斜率；Ghaemmaghami et al.(2023)；对 Kleinberg burst 的形态细化",
    "M-融合EN(画像+时间+自洽+组合+激增)": "深度集成/最佳实践混合(NEO+IMF+ILO 多信号) 的启发式近似",
}


def auc(items, golden):
    """按分数降序排序计算 PR-AUC。"""
    tru = {tid for tid, v in golden.items() if v}
    tp = fp = 0
    a = 0.0
    prev = 0.0
    for tid, _ in items:
        if tid in tru:
            tp += 1
        else:
            fp += 1
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / len(tru) if tru else 0.0
        a += (r - prev) * p
        prev = r
    return a


def eval_method(score, golden):
    items = sorted(score.items(), key=lambda kv: -kv[1])
    k = sum(1 for v in golden.values() if v)
    topk = items[: max(k, 1)]
    hit = sum(1 for tid, _ in topk if golden.get(tid))
    return {
        "PR_AUC": round(auc(items, golden), 4),
        "precision_at_k": round(hit / len(topk), 4),
        "recall_at_k": round(hit / k, 4) if k else 0.0,
    }


def main() -> None:
    seeds = [7, 21, 42, 99, 2024, 777, 11, 1234, 5, 2026]
    per_seed = {}
    per_seed_disc = {}
    for seed in seeds:
        themes, golden, batch, types = make_dataset(seed)
        r = {}
        for name, fn in METHODS.items():
            score = fn(themes, golden, batch)
            r[name] = eval_method(score, golden)
        per_seed[seed] = r
        # 判别说明：每个方法在 deep_emerging / stable_trap / normal_common 的平均得分
        dsc = {}
        for name, fn in METHODS.items():
            score = fn(themes, golden, batch)
            by_kind = defaultdict(list)
            for th in themes:
                by_kind[th.kind].append(score[th.tid])
            dsc[name] = {kk: round(sum(v) / len(v), 3) if v else 0.0 for kk, v in by_kind.items()}
        per_seed_disc[seed] = dsc

    # 平均指标
    agg: dict[str, dict[str, list[float]]] = defaultdict(lambda: {"PR_AUC": [], "precision_at_k": [], "recall_at_k": []})
    for seed, r in per_seed.items():
        for name, m in r.items():
            for kk in ("PR_AUC", "precision_at_k", "recall_at_k"):
                agg[name][kk].append(m[kk])
    summary = {}
    for name, v in agg.items():
        n = len(v["PR_AUC"])
        summary[name] = {kk: round(sum(vv) / n, 4) for kk, vv in v.items()}

    # 平均判别得分（deep / trap / common）
    disc_agg: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for seed, dsc in per_seed_disc.items():
        for name, g in dsc.items():
            for kind, v in g.items():
                disc_agg[name][kind].append(v)
    disc = {}
    for name, g in disc_agg.items():
        disc[name] = {kk: round(sum(v) / len(v), 3) for kk, v in g.items()}
        disc[name]["deep_minus_max_fp"] = round(
            g["deep_emerging"][0] - max(g["stable_trap"][0], g["normal_common"][0]), 3
        )

    result = {
        "说明": (
            "v3 去泄漏基准：新兴不再绑定'新词+晚出现'；NEW_SKILLS 同时出现在新兴与常见(含稳定陷阱)主题；"
            "时间戳(batch_of_skill)与主题是否'最近激增'解耦。"
            "陷阱: stable_trap=已稳定采用新技术的成熟岗位(假阳性)，deep_emerging=常见词新组合(假阴性来源/深藏新兴)。"
        ),
        "方法出处映射": SOURCES,
        "per_seed": per_seed,
        "mean_summary": summary,
        "mean_by_trap": disc,
        "n_seeds": len(seeds),
        "seeds": seeds,
    }
    out_path = "evaluation/emerging_methods_benchmark.json"
    out_file = Path(out_path)
    out_file.resolve().parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print("== 平均指标（PR-AUC / P@k / R@k，%d seed）==" % len(seeds))
    print(f"{'方法':38s} AUC  P@k  R@k")
    for name, m in sorted(summary.items(), key=lambda kv: -kv[1]["PR_AUC"]):
        print(f"{name:38s} {m['PR_AUC']:.3f} {m['precision_at_k']:.3f} {m['recall_at_k']:.3f}")

    print("\n== 按陷阱的判别分数（deep>/trap/common 平均得分，数值越大越被判为新兴）==")
    print(f"{'方法':38s} {('deep  trap  cmn  deep-maxfp').rjust(22)}")
    for name, g in sorted(disc.items(), key=lambda kv: -kv[1]["deep_minus_max_fp"]):
        print(
            f"{name:38s} {g['deep_emerging']:5.2f} {g['stable_trap']:5.2f} {g['normal_common']:5.2f} {g['deep_minus_max_fp']:7.3f}"
        )
    print(f"\n明细/出处映射/判别已写入 {out_file}")


if __name__ == "__main__":
    main()