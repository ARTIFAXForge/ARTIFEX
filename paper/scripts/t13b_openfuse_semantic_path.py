# -*- coding: utf-8 -*-
"""T13b · 模拟 OpenFuse 的生产路径：lexical blocking + 语义候选 + 判定层

T13 只跑了 lexical blocking，81/100 对根本没进候选（跨语言/缩写没有字面重叠）。
但生产环境还有一条语义候选路径（Qdrant 嵌入召回），通过
`resolve(..., semantic_candidate_pairs=...)` 注入。本脚本模拟这条路径：

  C1 · 理想召回：把每一对都作为语义候选注入（假设候选生成完美）
  C2 · 真实召回：只注入 bge-m3 余弦 ≥ 0.70 的对（一个现实的语义候选生成器）

然后看判定层：跨语言对进了候选之后，是被判 EXACT、RELATED、DIFFERENT 还是 ABSTAIN？
ABSTAIN 会进 LLM 复核，所以同时给出「完美 LLM 复核 ABSTAIN」的上界。

只读仓库与本地模型缓存，不调用任何外部服务。
"""
from __future__ import annotations

import collections
import io
import json
import os
import re
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.path.insert(0, paths.BACKEND_SRC)
sys.stdout.reconfigure(encoding="utf-8")

from artifex.ontology.skill import normalize_ontology_name  # noqa: E402
from artifex.ontology.skill_resolver import (  # noqa: E402
    JointOpenWorldSkillResolver, SkillObservation, SkillProfile,
)

GOLD = os.path.join(paths.DATA, "dev_gold_recovered.jsonl")
SEM = os.path.join(paths.ARTIFACTS, "semantic_matching.json")
T13 = os.path.join(paths.ARTIFACTS, "openfuse_on_gold.json")
OUT = paths.ARTIFACTS
CJK = re.compile(r"[\u4e00-\u9fff]")
DOMAIN_TO_CATEGORY = json.load(io.open(T13, encoding="utf-8"))["domain_to_category"]


def make_profile(name, sid, cat, field):
    prefix = normalize_ontology_name(name).replace(" ", "_") or sid
    obs = (SkillObservation(job_version_id=f"{prefix}_0", field_name=field,
                            title=f"{field}工程师", evidence_ids=frozenset()),)
    return SkillProfile(skill_id=sid, name=name, normalized_name=normalize_ontology_name(name),
                        category=cat, status="draft", aliases=(), observations=obs)


def decide(left, right, cat, field, inject):
    pl, pr = make_profile(left, "L", cat, field), make_profile(right, "R", cat, field)
    plan = JointOpenWorldSkillResolver().resolve(
        [pl, pr], semantic_candidate_pairs=(("L", "R"),) if inject else ())
    for d in plan.decisions:
        if {d.left_skill_id, d.right_skill_id} == {"L", "R"}:
            return d.relation.value, list(d.features.rules), list(d.features.blockers)
    return "NO_CANDIDATE", [], []


def metrics(rows, key="pred"):
    tp = sum(1 for r in rows if r[key] and r["gold"]); fp = sum(1 for r in rows if r[key] and not r["gold"])
    fn = sum(1 for r in rows if not r[key] and r["gold"]); tn = sum(1 for r in rows if not r[key] and not r["gold"])
    p = tp / (tp + fp) if tp + fp else 1.0; rc = tp / (tp + fn) if tp + fn else 0.0
    return {"P": round(p, 4), "R": round(rc, 4), "F1": round(2 * p * rc / (p + rc), 4) if p + rc else 0.0,
            "acc": round((tp + tn) / len(rows), 4), "false_merge_rate": round(fp / (fp + tn), 4) if fp + tn else 0.0,
            "tp": tp, "fp": fp, "fn": fn, "tn": tn}


def main() -> int:
    gold = [json.loads(l) for l in io.open(GOLD, encoding="utf-8") if l.strip()]
    cos = {(p["left"], p["right"]): p["cos"] for p in json.load(io.open(SEM, encoding="utf-8"))["calibration"]["pairs"]}
    configs = {"C1_理想召回": lambda g: True, "C2_bge-m3≥0.70召回": lambda g: cos.get((g["left"], g["right"]), 0) >= 0.70}
    res = {}
    for name, sel in configs.items():
        rows = []
        for g in gold:
            cat = DOMAIN_TO_CATEGORY[g["gold_domain"]]
            inj = sel(g)
            rel, rules, blk = decide(g["left"], g["right"], cat, g["gold_domain"], inj)
            xl = bool(CJK.search(g["left"])) != bool(CJK.search(g["right"]))
            rows.append({"left": g["left"], "right": g["right"], "gold": bool(g["expected"]),
                         "relation_type": g["gold_relation_type"], "xling": xl, "injected": inj,
                         "decision": rel, "pred": rel == "EXACT",
                         "pred_ub": (bool(g["expected"]) if rel == "ABSTAIN" else rel == "EXACT"),
                         "rules": rules, "blockers": blk})
        dist = collections.Counter((r["gold"], r["decision"]) for r in rows)
        xdist = collections.Counter((r["gold"], r["xling"], r["decision"]) for r in rows)
        res[name] = {"metrics_deterministic": metrics(rows), "metrics_upper_bound_perfect_llm": metrics(rows, "pred_ub"),
                     "abstain": sum(1 for r in rows if r["decision"] == "ABSTAIN"),
                     "injected": sum(1 for r in rows if r["injected"]),
                     "distribution": {f"{'同' if g else '异'}→{d}": c for (g, d), c in sorted(dist.items())},
                     "by_lang": {f"{'同' if g else '异'}|{'跨语言' if x else '同语言'}|{d}": c
                                 for (g, x, d), c in sorted(xdist.items())},
                     "rows": rows}

    out = {"generated_at": "2026-10-02", "configs": res}
    json.dump(out, io.open(os.path.join(OUT, "openfuse_semantic_path.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    for name, r in res.items():
        m, u = r["metrics_deterministic"], r["metrics_upper_bound_perfect_llm"]
        print("== %s ==  注入候选 %d 对" % (name, r["injected"]))
        print("  确定性层       P=%.3f R=%.3f F1=%.3f acc=%.3f FMR=%.3f" % (m["P"], m["R"], m["F1"], m["acc"], m["false_merge_rate"]))
        print("  +完美LLM复核   P=%.3f R=%.3f F1=%.3f acc=%.3f FMR=%.3f  (ABSTAIN=%d)"
              % (u["P"], u["R"], u["F1"], u["acc"], u["false_merge_rate"], r["abstain"]))
        print("  分布:", r["distribution"])
    print("已写出:", os.path.join(OUT, "openfuse_semantic_path.json"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
