# -*- coding: utf-8 -*-
"""T13 · OpenFuse 在人工技能对 gold 上的表现（确定性层，离线）

问题
----
OpenFuse 能不能判对「这两个技能名是不是同一个技能」？
文献基线 ESCO+E5+LLM 在同一 gold 上：acc 0.940 / P 1.000 / R 0.880 / F1 0.936 / 误合并 0.000。

做法
----
- 直接调用仓库真实的 `JointOpenWorldSkillResolver().resolve(profiles)`，
  构造方式与仓库单元测试的 `make_profile` 完全一致
- 每对独立求解（两个 profile），取这一对的 PairDecision
- **只跑确定性层**：不接 LLM。ABSTAIN 视为「不合并」（与 OpenFuse 精确率优先的设计一致），
  并单独报告 ABSTAIN 的数量 = 若接上 LLM 复核所需的调用量
- 合并判定：relation == EXACT

category 的处理（**跑之前声明，避免事后调参**）
----
OpenFuse 的 curated 别名规则按 category 开关，而 gold 对没有 category。两种配置都跑：
  A · 中性：全部用 `domain_knowledge`（不在任何 curated 规则集里）→ 只测名称/别名逻辑
  B · 领域映射：按下表把 gold 的 10 个领域映射到 1.3.0 分类（一对两侧同一 category）

只读仓库，产出只写到 paper/ 下，不调用任何外部服务。
"""
from __future__ import annotations

import collections
import io
import json
import os
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.path.insert(0, paths.BACKEND_SRC)
sys.stdout.reconfigure(encoding="utf-8")

from artifex.ontology.skill import normalize_ontology_name  # noqa: E402
from artifex.ontology.skill_resolver import (  # noqa: E402
    JointOpenWorldSkillResolver, SkillObservation, SkillProfile, SkillRelation,
)

GOLD = os.path.join(paths.DATA, "dev_gold_recovered.jsonl")
BASE = os.path.join(paths.BACKEND, "evaluation", "dev_input_esco_deepseek_results.json")
SEM = os.path.join(paths.ARTIFACTS, "semantic_matching.json")
OUT = paths.ARTIFACTS

# —— 跑之前声明的映射 ——
DOMAIN_TO_CATEGORY = {
    "供应链与物流": "operations_supply_chain",
    "数据与人工智能": "data_ai",
    "财务法务与人力": "business_finance",
    "工程建设与环境": "science_engineering",
    "制造与质量": "quality_safety",
    "软件开发与IT": "software_development",
    "产品设计与市场": "design_creative",
    "医疗与实验室": "domain_knowledge",
    "销售运营与客服": "sales_marketing",
    "教育语言与科研": "education_training",
}


def make_profile(name, skill_id, category, field):
    prefix = normalize_ontology_name(name).replace(" ", "_") or skill_id
    obs = (SkillObservation(job_version_id=f"{prefix}_0", field_name=field,
                            title=f"{field}工程师", evidence_ids=frozenset()),)
    return SkillProfile(skill_id=skill_id, name=name,
                        normalized_name=normalize_ontology_name(name),
                        category=category, status="draft", aliases=(), observations=obs)


def decide(left, right, category, field):
    pl = make_profile(left, "skill_left", category, field)
    pr = make_profile(right, "skill_right", category, field)
    plan = JointOpenWorldSkillResolver().resolve([pl, pr])
    for d in plan.decisions:
        if {d.left_skill_id, d.right_skill_id} == {"skill_left", "skill_right"}:
            return d.relation.value, list(d.features.rules), list(d.features.blockers)
    return "NO_CANDIDATE", [], []


def metrics(rows):
    tp = sum(1 for r in rows if r["pred"] and r["gold"])
    fp = sum(1 for r in rows if r["pred"] and not r["gold"])
    fn = sum(1 for r in rows if not r["pred"] and r["gold"])
    tn = sum(1 for r in rows if not r["pred"] and not r["gold"])
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "P": round(p, 4), "R": round(r, 4),
            "F1": round(f1, 4), "acc": round((tp + tn) / len(rows), 4),
            "false_merge_rate": round(fp / (fp + tn), 4) if fp + tn else 0.0}


def run(config):
    gold = [json.loads(l) for l in io.open(GOLD, encoding="utf-8") if l.strip()]
    rows = []
    for g in gold:
        cat = "domain_knowledge" if config == "neutral" else DOMAIN_TO_CATEGORY[g["gold_domain"]]
        rel, rules, blockers = decide(g["left"], g["right"], cat, g["gold_domain"])
        rows.append({"case_id": g["case_id"], "left": g["left"], "right": g["right"],
                     "gold": bool(g["expected"]), "relation_type": g["gold_relation_type"],
                     "difficulty": g["gold_difficulty"], "category": cat,
                     "decision": rel, "pred": rel == "EXACT",
                     "rules": rules, "blockers": blockers})
    return rows


def main() -> int:
    base = json.load(io.open(BASE, encoding="utf-8"))["metrics"]
    sem = json.load(io.open(SEM, encoding="utf-8"))["calibration"]
    s085 = next(r for r in sem["sweep"] if abs(r["t"] - 0.85) < 1e-6)

    results = {}
    for cfg in ("neutral", "domain_mapped"):
        rows = run(cfg)
        dist = collections.Counter((r["gold"], r["decision"]) for r in rows)
        abstain = sum(1 for r in rows if r["decision"] == "ABSTAIN")
        abstain_pos = sum(1 for r in rows if r["decision"] == "ABSTAIN" and r["gold"])
        m = metrics(rows)
        # 上界：若 ABSTAIN 全部交给一个完美的 LLM 判官
        ub_rows = [dict(r, pred=(r["gold"] if r["decision"] == "ABSTAIN" else r["pred"])) for r in rows]
        ub = metrics(ub_rows)
        by_rel = collections.defaultdict(lambda: collections.Counter())
        for r in rows:
            by_rel[(r["gold"], r["relation_type"])][r["decision"]] += 1
        rule_hits = collections.Counter(x for r in rows if r["pred"] for x in r["rules"])
        results[cfg] = {"metrics": m, "upper_bound_perfect_llm": ub,
                        "abstain": abstain, "abstain_on_positive": abstain_pos,
                        "distribution": {f"{'同' if g else '异'}→{d}": c for (g, d), c in dist.items()},
                        "by_relation": {f"{'同' if g else '异'}|{rt}": dict(c) for (g, rt), c in by_rel.items()},
                        "rules_behind_merges": dict(rule_hits.most_common()),
                        "rows": rows}

    out = {"generated_at": "2026-10-02", "domain_to_category": DOMAIN_TO_CATEGORY,
           "baseline_esco_e5_llm": base,
           "baseline_bge_m3": {"t0.85": s085, "best_f1": sem["best_f1"], "zero_fm": sem["zero_false_merge"]},
           "openfuse": results}
    os.makedirs(OUT, exist_ok=True)
    json.dump(out, io.open(os.path.join(OUT, "openfuse_on_gold.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    L = []
    w = L.append
    w("# T13 · OpenFuse 在人工技能对 gold 上的表现（确定性层）\n")
    w("> 直接调用仓库真实的 `JointOpenWorldSkillResolver().resolve()`，构造方式与单元测试的 "
      "`make_profile` 一致。**只跑确定性层，不接 LLM**；ABSTAIN 视为不合并，并单独报告其数量。\n")
    w("> category 处理在跑之前就声明了，两种配置都报：")
    w("> A · **中性**（全部 `domain_knowledge`，curated 规则不触发）／ B · **领域映射**（见文末映射表）\n")
    w("## 一、四方对比（同一 100 对 gold）\n")
    w("| 方法 | 需要 LLM | Precision | Recall | F1 | Accuracy | **误合并率** |")
    w("|---|---|---:|---:|---:|---:|---:|")
    w(f"| ESCO + E5 + LLM（文献基线） | ✅ 每对都调 | {base['precision']:.3f} | {base['recall']:.3f} | "
      f"{base['f1']:.3f} | {base['accuracy']:.3f} | {base['false_merge_rate']:.3f} |")
    w(f"| bge-m3 余弦 t=0.85 | ❌ | {s085['P']:.3f} | {s085['R']:.3f} | {s085['F1']:.3f} | "
      f"{s085['acc']:.3f} | {s085['false_merge_rate']:.3f} |")
    w(f"| bge-m3 余弦 最佳F1 t={sem['best_f1']['t']} | ❌ | {sem['best_f1']['P']:.3f} | {sem['best_f1']['R']:.3f} | "
      f"{sem['best_f1']['F1']:.3f} | {sem['best_f1']['acc']:.3f} | {sem['best_f1']['false_merge_rate']:.3f} |")
    for cfg, lab in (("neutral", "OpenFuse 确定性层 · A 中性"), ("domain_mapped", "OpenFuse 确定性层 · B 领域映射")):
        m = results[cfg]["metrics"]
        w(f"| **{lab}** | ❌ | **{m['P']:.3f}** | **{m['R']:.3f}** | **{m['F1']:.3f}** | "
          f"**{m['acc']:.3f}** | **{m['false_merge_rate']:.3f}** |")
    for cfg, lab in (("neutral", "A"), ("domain_mapped", "B")):
        u = results[cfg]["upper_bound_perfect_llm"]
        a = results[cfg]["abstain"]
        w(f"| *OpenFuse {lab} + 完美 LLM 复核 ABSTAIN（上界）* | 仅 {a} 对 | {u['P']:.3f} | {u['R']:.3f} | "
          f"{u['F1']:.3f} | {u['acc']:.3f} | {u['false_merge_rate']:.3f} |")
    w("")
    w("## 二、判定分布\n")
    for cfg, lab in (("neutral", "A 中性"), ("domain_mapped", "B 领域映射")):
        w(f"**{lab}**\n")
        w("| 人判 → OpenFuse 判 | 对数 |")
        w("|---|---:|")
        for k, v in sorted(results[cfg]["distribution"].items()):
            w(f"| {k} | {v} |")
        w(f"\nABSTAIN 共 **{results[cfg]['abstain']}** 对（其中人判同一技能的 {results[cfg]['abstain_on_positive']} 对）"
          f"——这就是接上 LLM 复核时的调用量。\n")
    w("## 三、按关系类型看（B 领域映射）\n")
    w("重点看两个嵌入失效模式：**缩写-全称**（真同义但嵌入分低）和**相邻概念**（不同技能但嵌入分高）。\n")
    w("| 人判 | 关系类型 | OpenFuse 判定分布 |")
    w("|---|---|---|")
    for k, v in sorted(results["domain_mapped"]["by_relation"].items(), key=lambda x: (x[0][0] != "同", x[0])):
        g, rt = k.split("|", 1)
        w(f"| {g} | {rt} | {json.dumps(v, ensure_ascii=False)} |")
    w("")
    w("## 四、合并背后的规则\n")
    for cfg, lab in (("neutral", "A"), ("domain_mapped", "B")):
        w(f"**{lab}**：`{json.dumps(results[cfg]['rules_behind_merges'], ensure_ascii=False)}`\n")
    w("## 五、声明的领域 → category 映射\n")
    w("| gold 领域 | 1.3.0 category |")
    w("|---|---|")
    for k, v in DOMAIN_TO_CATEGORY.items():
        w(f"| {k} | `{v}` |")
    io.open(os.path.join(OUT, "openfuse_on_gold.md"), "w", encoding="utf-8").write("\n".join(L))

    print("基线 ESCO+E5+LLM  P=%.3f R=%.3f F1=%.3f acc=%.3f FMR=%.3f"
          % (base["precision"], base["recall"], base["f1"], base["accuracy"], base["false_merge_rate"]))
    for cfg in ("neutral", "domain_mapped"):
        m = results[cfg]["metrics"]; u = results[cfg]["upper_bound_perfect_llm"]
        print("OpenFuse %-13s P=%.3f R=%.3f F1=%.3f acc=%.3f FMR=%.3f | ABSTAIN=%d | 上界 F1=%.3f"
              % (cfg, m["P"], m["R"], m["F1"], m["acc"], m["false_merge_rate"],
                 results[cfg]["abstain"], u["F1"]))
        print("   分布:", results[cfg]["distribution"])
    print("已写出:", os.path.join(OUT, "openfuse_on_gold.md"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
