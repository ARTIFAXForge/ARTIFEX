"""新兴岗位发现端到端评测（含聚类层 + 新颖度筛选层）。

与 tools/benchmark_emerging_methods.py（跳过聚类、只在给定主题上打分）不同，
本评测从 ``JobListing`` 语料直接调用生产 ``run_discovery`` / ``cluster_listings``
全链路，度量两类真实痛点：

1. 聚类质量（过度合并 / 过度拆分）：
   - trap_chain：A~B、B~C 相似但 A~C 不相似，单连接连通分量会链式合并；
   - trap_title：标题编辑相似但技能几乎不同的常规主题（如 前端/后端工程师）。
2. 新颖度筛选质量（误报 / 漏报）：
   - trap_longtail：常规主题 + 每成员 1 个全语料唯一的长尾技能；
   - trap_empty：无必需技能的常规岗位（不应因"缺证据"被判新兴）；
   - trap_stable_newskill：成熟规模主题偶尔采用 1 个新技术（新技能 != 新兴）；
   - emerging_combo：常见技能的**跨领域新组合**（应检出，考验组合新颖信号）；
   - emerging_newskill：小簇 + 新技能（应检出，考验覆盖先验信号）。

运行：在 backend 下  .venv/Scripts/python.exe tools/benchmark_emerging_e2e.py
输出：多 seed 平均的聚类/候选指标与按陷阱类型分组的错误明细，
      写入 evaluation/emerging_e2e_benchmark.json
"""

from __future__ import annotations

import json
import random
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from artifex.discovery.cluster import cluster_listings  # noqa: E402
from artifex.discovery.pipeline import (  # noqa: E402
    DEFAULT_MIN_PAIR_SIMILARITY,
    DEFAULT_TITLE_RATIO,
    run_discovery,
)
from artifex.discovery.schema import JobListing, ListingSkill  # noqa: E402

# ---------------------------------------------------------------- 数据构造

FIELDS = ["软件开发", "数据", "运维", "安全", "测试", "产品"]

# 领域技能池（含跨领域通用技能：Python/SQL/Linux/Git 等，是真实世界过度合并的来源）
FIELD_SKILLS = {
    "软件开发": ["Python", "Java", "SQL", "Git", "Docker", "Kubernetes", "REST", "微服务", "单元测试", "CI/CD", "Linux", "系统设计"],
    "数据": ["Python", "SQL", "数据建模", "OLAP", "ETL", "指标体系", "A/B实验", "报表可视化", "Linux", "数据治理", "数仓分层", "调度编排"],
    "运维": ["Linux", "Docker", "Kubernetes", "CI/CD", "监控告警", "SQL", "自动化脚本", "发布管理", "容量规划", "故障演练", "网络协议", "配置管理"],
    "安全": ["渗透测试", "安全审计", "漏洞分析", "安全编码", "合规", "应急响应", "威胁建模", "Linux", "等保测评", "风险量化", "密钥管理", "安全运营"],
    "测试": ["测试自动化", "接口测试", "用例设计", "质量度量", "Python", "缺陷管理", "性能测试", "Linux", "混沌工程", "覆盖率分析", "环境治理", "回归策略"],
    "产品": ["需求分析", "竞品分析", "原型设计", "数据指标", "项目推进", "用户研究", "PRD", "SQL", "增长实验", "商业分析", "路线图规划", "跨端协作"],
}

# 新兴专属技能池（技能本身全新）
NEW_SKILLS = ["大模型微调", "RAG", "提示工程", "向量检索", "Agent编排", "隐私计算",
              "联邦学习", "数据血缘", "实时计算", "安全大模型", "AI红队", "合规科技"]

# 通用技能（真实世界中跨主题广泛出现的工程基础技能）。评测里以概率注入各常规
# 主题成员，模拟真实的分布——否则"Git 只在一个主题出现"会让算法把常规低频
# 技能误认为新技能（语料内统计上二者确实不可区分）。
UNIVERSAL_SKILLS = ["Git", "Linux", "Docker"]
UNIVERSAL_RATE = 0.3

TITLE_SUFFIX = ["工程师", "专员", "经理", "分析师", "架构师", "专家"]


@dataclass
class GoldenTheme:
    tid: str
    kind: str  # established | trap_* | emerging_*
    is_emerging: bool
    member_ids: list[str] = field(default_factory=list)


@dataclass
class Dataset:
    listings: tuple[JobListing, ...]
    themes: list[GoldenTheme]
    # job_id -> tid
    membership: dict[str, str]


def _mk_listing(jid: str, name: str, fld: str, required: list[str], preferred: list[str] | None = None) -> JobListing:
    skills = tuple(ListingSkill(skill_id=s, name=s, weight=1.0, requirement_type="required") for s in required)
    if preferred:
        skills += tuple(ListingSkill(skill_id=s, name=s, weight=0.5, requirement_type="preferred") for s in preferred)
    return JobListing(job_id=jid, job_version_id=f"{jid}:v1", name=name, field=fld, skills=skills)


def build_dataset(seed: int) -> Dataset:
    rng = random.Random(seed)
    listings: list[JobListing] = []
    themes: list[GoldenTheme] = []
    membership: dict[str, str] = {}
    counter = 0

    def add_theme(kind: str, is_emerging: bool, field_: str, name: str,
                  core: list[str], n_members: int, *, extra_pool: list[str] | None = None,
                  per_member_extra: int = 1, longtail: bool = False,
                  new_skill: str | None = None, required: bool = True,
                  titles: list[str] | None = None) -> GoldenTheme:
        nonlocal counter
        theme = GoldenTheme(tid=f"{kind}_{len(themes)}", kind=kind, is_emerging=is_emerging)
        pool = extra_pool if extra_pool is not None else [s for s in FIELD_SKILLS[field_] if s not in core]
        for m in range(n_members):
            counter += 1
            jid = f"j{counter:04d}"
            req = list(core)
            if per_member_extra > 0 and pool:
                req += rng.sample(pool, min(per_member_extra, len(pool)))
            if longtail:
                req.append(f"长尾技能_{theme.tid}_{m}")  # 全语料唯一
            if new_skill:
                req.append(new_skill)
            if kind.startswith(("established", "trap_")) and rng.random() < UNIVERSAL_RATE:
                req.append(rng.choice(UNIVERSAL_SKILLS))
            rng.shuffle(req)
            title = titles[m % len(titles)] if titles else f"{name}{rng.choice(TITLE_SUFFIX)}"
            listings.append(_mk_listing(jid, title, field_, req if required else [],
                                        preferred=req if not required else None))
            theme.member_ids.append(jid)
            membership[jid] = theme.tid
        themes.append(theme)
        return theme

    # ---- 1) 常规成熟主题：每领域 4 个，成员 5-8，核心技能 3 个（主题间可共享 1-2 个）
    for fld, pool in FIELD_SKILLS.items():
        prev_cores: list[list[str]] = []
        for t in range(4):
            core = rng.sample(pool, 3)
            # 与本领域上一个主题刻意共享 1 个核心技能（同领域主题天然相近，考验聚类边界）
            if t > 0 and prev_cores:
                core[0] = prev_cores[t - 1][0]
            prev_cores.append(core)
            add_theme("established", False, fld, f"{fld}主题{t}", core, rng.randint(5, 8),
                      per_member_extra=rng.randint(1, 2))

    # ---- 2) trap_title：标题编辑相似但技能几乎不同（前端 vs 后端类）
    sw = FIELD_SKILLS["软件开发"]
    add_theme("trap_title", False, "软件开发", "前端开发工程师",
              ["REST", "微服务", "系统设计"], 4, titles=["前端开发工程师"] * 4,
              extra_pool=[s for s in sw if s not in ("REST", "微服务", "系统设计", "Java", "SQL")])
    add_theme("trap_title", False, "软件开发", "后端开发工程师",
              ["Java", "SQL", "Git"], 4, titles=["后端开发工程师"] * 4,
              extra_pool=[s for s in sw if s not in ("REST", "微服务", "系统设计", "Java", "SQL")])

    # ---- 3) trap_chain：A~B 共享对、B~C 共享对、A~C 不共享 —— 单连接会链式合并
    data_pool = FIELD_SKILLS["数据"]
    ops_pool = FIELD_SKILLS["运维"]
    sec_pool = FIELD_SKILLS["安全"]
    a_core = ["Python", "SQL", "指标体系"]
    b_core = ["Python", "SQL", "Linux", "Docker"]  # 与 A 共享 Python/SQL，与 C 共享 Linux/Docker
    c_core = ["Linux", "Docker", "监控告警"]
    add_theme("trap_chain", False, "数据", "数据分析师", a_core, 3, extra_pool=data_pool)
    add_theme("trap_chain", False, "运维", "基础设施工程师", b_core, 3,
              extra_pool=[s for s in ops_pool if s not in b_core])
    add_theme("trap_chain", False, "安全", "安全运维工程师", c_core, 3,
              extra_pool=[s for s in sec_pool if s not in ("Linux",)])

    # ---- 4) trap_longtail：常规主题 + 每成员 1 个全语料唯一长尾技能
    core = rng.sample(FIELD_SKILLS["数据"], 3)
    add_theme("trap_longtail", False, "数据", "数据治理专员", core, 5,
              per_member_extra=1, longtail=True)

    # ---- 5) trap_empty：无必需技能的常规岗位（只有 preferred）
    core = rng.sample(FIELD_SKILLS["产品"], 3)
    add_theme("trap_empty", False, "产品", "产品运营", core, 3, required=False)

    # ---- 6) trap_stable_newskill：成熟规模主题采用 1 个新技术（新技能 != 新兴）
    core = rng.sample(FIELD_SKILLS["软件开发"], 3)
    add_theme("trap_stable_newskill", False, "软件开发", "平台软件工程师", core, 6,
              per_member_extra=1, new_skill="大模型微调")

    # ---- 7) emerging_combo：常见技能的跨领域新组合（组合新颖，成员 2-3）
    combo_specs = [
        ("数据", ["SQL", "指标体系"], "安全", ["威胁建模", "安全审计"], "安全数据分析"),
        ("软件开发", ["Python", "REST"], "产品", ["用户研究", "原型设计"], "AI产品工程师"),
        ("运维", ["Kubernetes", "监控告警"], "测试", ["性能测试", "混沌工程"], "稳定性工程"),
    ]
    for f1, s1, f2, s2, nm in combo_specs:
        core = s1 + s2
        add_theme("emerging_combo", True, f1, nm, core, rng.randint(2, 3),
                  extra_pool=[], per_member_extra=0)

    # ---- 8) emerging_newskill：小簇 + 新技能（覆盖先验）
    for i, (fld, nm) in enumerate([("数据", "实时数湖工程师"), ("安全", "AI红队专家")]):
        core = rng.sample([s for s in FIELD_SKILLS[fld] if s != "Linux"], 2)
        add_theme("emerging_newskill", True, fld, nm, core, rng.randint(2, 3),
                  per_member_extra=0, new_skill=NEW_SKILLS[6 + i])

    rng.shuffle(listings)
    return Dataset(listings=tuple(listings), themes=themes, membership=membership)


# ---------------------------------------------------------------- 指标计算

def eval_clustering(
    ds: Dataset,
    *,
    min_pair_similarity: float = DEFAULT_MIN_PAIR_SIMILARITY,
    title_ratio: float = DEFAULT_TITLE_RATIO,
) -> dict[str, float]:
    clusters = cluster_listings(
        ds.listings,
        min_pair_similarity=min_pair_similarity,
        title_ratio=title_ratio,
    )
    n = len(ds.listings)
    multi_theme_clusters = 0
    purity_hit = 0
    singleton = 0
    for cl in clusters:
        tids = Counter(ds.membership[m.job_id] for m in cl)
        if len(cl) == 1:
            singleton += 1
        if len(tids) >= 2:
            multi_theme_clusters += 1
        purity_hit += tids.most_common(1)[0][1]
    # golden 主题被拆散（成员 >= 3 的主题）
    split = 0
    for theme in ds.themes:
        if len(theme.member_ids) < 3:
            continue
        cluster_ids = set()
        for cl in clusters:
            for m in cl:
                if ds.membership[m.job_id] == theme.tid:
                    cluster_ids.add(id(cl))
        if len(cluster_ids) > 1:
            split += 1
    big_themes = sum(1 for t in ds.themes if len(t.member_ids) >= 3)
    return {
        "n_clusters": float(len(clusters)),
        "over_merge_rate": multi_theme_clusters / max(len(clusters), 1),
        "purity": purity_hit / max(n, 1),
        "singleton_ratio": singleton / max(len(clusters), 1),
        "split_rate": split / max(big_themes, 1),
        "largest_cluster": float(max((len(c) for c in clusters), default=0)),
    }


def eval_candidates(ds: Dataset, **discovery_kwargs: object) -> dict[str, float]:
    result = run_discovery(ds.listings, **discovery_kwargs)  # type: ignore[arg-type]
    tp = 0
    fp = 0
    fp_kinds: Counter[str] = Counter()
    detected_emerging: set[str] = set()
    for cand in result.candidates:
        member_tids = [ds.membership[m.job_id] for m in cand.members]
        tid_counts = Counter(member_tids)
        major_tid, major_n = tid_counts.most_common(1)[0]
        theme = next(t for t in ds.themes if t.tid == major_tid)
        if theme.is_emerging and major_n >= len(member_tids) // 2 + 1:
            tp += 1
            detected_emerging.add(theme.tid)
        else:
            fp += 1
            for tid in tid_counts:
                t = next(x for x in ds.themes if x.tid == tid)
                fp_kinds[t.kind] += 1
    emerging_total = sum(1 for t in ds.themes if t.is_emerging)
    normal_total = sum(1 for t in ds.themes if not t.is_emerging)
    precision = tp / max(tp + fp, 1)
    recall = len(detected_emerging) / max(emerging_total, 1)
    fpr = sum(1 for t in ds.themes if not t.is_emerging and t.tid in {
        tid for cand in result.candidates
        for tid in {ds.membership[m.job_id] for m in cand.members}
    }) / max(normal_total, 1)
    f1 = 2 * precision * recall / max(precision + recall, 1e-9)
    return {
        "n_candidates": float(len(result.candidates)),
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "fpr": fpr,
        "tp": float(tp),
        "fp": float(fp),
        "fp_by_kind": dict(fp_kinds),
    }


SEEDS = [7, 21, 42, 99, 2024, 777, 11, 1234, 5, 2026]


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="新兴岗位发现端到端评测")
    parser.add_argument("--label", default="run", help="轮次标签（写进 JSON 便于对比）")
    parser.add_argument("--min-sim", type=float, default=DEFAULT_MIN_PAIR_SIMILARITY)
    parser.add_argument("--title-ratio", type=float, default=DEFAULT_TITLE_RATIO)
    parser.add_argument("--seeds", type=str, default=None, help="逗号分隔的自定义 seed 列表（留出验证用）")
    args, passthrough = parser.parse_known_args()
    discovery_kwargs: dict[str, object] = {}
    it = iter(passthrough)
    for key in it:
        if key.startswith("--"):
            name = key[2:].replace("-", "_")
            try:
                val: object = next(it)
                discovery_kwargs[name] = float(val) if "." in str(val) else int(val)
            except StopIteration:
                break

    all_cluster: list[dict[str, float]] = []
    all_cand: list[dict[str, float]] = []
    fp_kinds_total: Counter[str] = Counter()
    discovery_kwargs.setdefault("min_pair_similarity", args.min_sim)
    discovery_kwargs.setdefault("title_ratio", args.title_ratio)
    seeds = [int(s) for s in args.seeds.split(",")] if args.seeds else SEEDS
    for seed in seeds:
        ds = build_dataset(seed)
        cl = eval_clustering(ds, min_pair_similarity=args.min_sim, title_ratio=args.title_ratio)
        cd = eval_candidates(ds, **discovery_kwargs)
        fp_kinds_total.update(Counter(cd.pop("fp_by_kind", {})))
        all_cluster.append(cl)
        all_cand.append(cd)

    def mean(rows: list[dict[str, float]], key: str) -> float:
        return sum(r[key] for r in rows) / len(rows)

    summary = {
        "label": args.label,
        "params": {
            "min_pair_similarity": args.min_sim,
            "title_ratio": args.title_ratio,
            **discovery_kwargs,
        },
        "seeds": seeds,
        "n_listings": len(build_dataset(seeds[0]).listings),
        "n_themes": len(build_dataset(seeds[0]).themes),
        "clustering": {k: round(mean(all_cluster, k), 4) for k in all_cluster[0]},
        "candidates": {k: round(mean(all_cand, k), 4) for k in all_cand[0]},
        "fp_by_kind_mean": {k: round(v / len(seeds), 2) for k, v in sorted(fp_kinds_total.items())},
        "per_seed": {
            str(seed): {
                "over_merge": round(c["over_merge_rate"], 3),
                "purity": round(c["purity"], 3),
                "precision": round(d["precision"], 3),
                "recall": round(d["recall"], 3),
                "fpr": round(d["fpr"], 3),
                "tp": int(d["tp"]),
                "fp": int(d["fp"]),
            }
            for seed, c, d in zip(seeds, all_cluster, all_cand)
        },
    }
    out = Path(__file__).resolve().parents[1] / "evaluation" / "emerging_e2e_benchmark.json"
    label = args.label
    n_emerging = sum(1 for t in build_dataset(seeds[0]).themes if t.is_emerging)
    print(f"[{label}] listings={summary['n_listings']} themes={summary['n_themes']} "
          f"(emerging={n_emerging}, normal=rest)")
    print(f"[聚类] over_merge_rate={summary['clustering']['over_merge_rate']:.3f} "
          f"purity={summary['clustering']['purity']:.3f} "
          f"split_rate={summary['clustering']['split_rate']:.3f} "
          f"largest={summary['clustering']['largest_cluster']:.0f}")
    print(f"[候选] P={summary['candidates']['precision']:.3f} "
          f"R={summary['candidates']['recall']:.3f} "
          f"F1={summary['candidates']['f1']:.3f} "
          f"FPR={summary['candidates']['fpr']:.3f} "
          f"TP={summary['candidates']['tp']:.1f} FP={summary['candidates']['fp']:.1f}")
    print(f"[误报来源(平均每seed)] {summary['fp_by_kind_mean']}")
    # 按 label 历史累积，便于跨轮对比
    history: dict[str, object] = {}
    if out.exists():
        try:
            history = json.loads(out.read_text(encoding="utf-8"))
            if not isinstance(history, dict) or "label" in history:
                history = {}
        except (OSError, json.JSONDecodeError):
            history = {}
    history[label] = summary
    out.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"written: {out}")


if __name__ == "__main__":
    main()
