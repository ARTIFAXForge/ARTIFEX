# -*- coding: utf-8 -*-
"""T39 · 分歧的机制：人与人、独立模型之间、蒸馏模型与老师之间，对不上的技能各是什么

A2 只在回放的 29 组（另一对模型）上拆过分歧（38.8% 表层、61.2% 实质）。这里用同一套确定性规则（直接复用
a2_instability_taxonomy.py 的 analyse：互相包含 / 只差包装词 / 字面相近 / 多对一重组 / 判不准的实质分歧），
在 T5 那 300 条上分别拆：
  人1 vs 人2（67 条双标）、DeepSeek vs GLM（独立）、DeepSeek vs 4B（蒸馏），以及在同样 67 条上的模型对，便于直接对比。
技能名先过 T17 的同一套规范化（人工和模型一样），所以这里拆的是**规范化之后还剩的**分歧。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t39_disagreement_mechanism.py --export data/annotation_results/T5_export_20261028-2256.json
输出：artifacts/t39_disagreement_mechanism.{md,json}
"""
from __future__ import annotations

import argparse
import collections
import importlib.util
import io
import json
import os
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
OUT = paths.ARTIFACTS
KINDS = ("containment", "wrapper", "near_synonym", "regroup")
NAMES = {"containment": "互相包含", "wrapper": "只差包装词", "near_synonym": "字面相近", "regroup": "多对一重组"}


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


a2 = _load("a2", "a2_instability_taxonomy.py")     # 复用分类规则与 bootstrap
t35 = _load("t35", "t35_instruments.py")           # 复用读入与运行名识别（经由 t17）


def decompose(x: dict, y: dict, ids) -> dict:
    counts = collections.Counter()
    ratios, examples = [], {k: [] for k in KINDS}
    for i in ids:
        only_x, only_y = sorted(x[i] - y[i]), sorted(y[i] - x[i])
        tot = len(only_x) + len(only_y)
        if not tot:
            continue
        matched, regroup, ua, ur = a2.analyse(only_y, only_x)
        for m in matched:
            counts[m["kind"]] += 2
            if len(examples[m["kind"]]) < 6:
                examples[m["kind"]].append(f"{m['removed']} ↔ {m['added']}")
        counts["regroup"] += len(regroup)
        for g in regroup:
            if len(examples["regroup"]) < 6:
                examples["regroup"].append(f"{g['removed']} → {g['merged_into']}")
        counts["unresolved"] += len(ua) + len(ur)
        ratios.append((tot - len(ua) - len(ur)) / tot)
    total = sum(counts.values())
    lo, hi = a2.boot_ci(ratios)
    return {"docs": len(ratios), "disagreeing_items": total,
            "share": {k: round(counts[k] / total, 4) if total else None for k in KINDS + ("unresolved",)},
            "explained_share": round(sum(counts[k] for k in KINDS) / total, 4) if total else None,
            "per_doc_explained_ci": [lo, hi], "examples": examples}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--export", required=True)
    a = ap.parse_args()
    gold = t35.t17.parse_export(a.export)
    preds = t35.t17.load_predictions()
    inst = {}
    for name, rows in preds.items():
        s = t35.short_name(name)
        if s in ("DeepSeek", "GLM_r1", "4B_r1"):
            inst[s] = {rid: r["_skills"] for rid, r in rows.items()}
    dbl = {rid: anns[:2] for rid, anns in gold.items() if len(anns) >= 2}
    h1 = {rid: v[0]["skills"] for rid, v in dbl.items()}
    h2 = {rid: v[1]["skills"] for rid, v in dbl.items()}
    dbl_ids = sorted(i for i in dbl if all(i in inst[m] for m in inst))
    all_ids = sorted(set.intersection(*(set(v) for v in inst.values())))
    o = {"on_doubles": {"人1 vs 人2": decompose(h1, h2, dbl_ids),
                        "DeepSeek vs GLM": decompose(inst["DeepSeek"], inst["GLM_r1"], dbl_ids),
                        "DeepSeek vs 4B（蒸馏）": decompose(inst["DeepSeek"], inst["4B_r1"], dbl_ids)},
         "on_all": {"DeepSeek vs GLM": decompose(inst["DeepSeek"], inst["GLM_r1"], all_ids),
                    "DeepSeek vs 4B（蒸馏）": decompose(inst["DeepSeek"], inst["4B_r1"], all_ids),
                    "4B vs GLM": decompose(inst["4B_r1"], inst["GLM_r1"], all_ids)},
         "n_doubles": len(dbl_ids), "n_all": len(all_ids)}
    json.dump(o, io.open(os.path.join(OUT, "t39_disagreement_mechanism.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    L = ["# T39 · 分歧的机制：人与人、独立模型之间、蒸馏模型与老师之间\n",
         "> 由 `scripts/t39_disagreement_mechanism.py` 生成。规则与 A2 相同（确定性、保守，判不准一律归入「实质分歧」）；"
         "技能名先过 T17 的规范化，所以拆的是规范化之后还剩的分歧。「可机械解释」= 互相包含 + 只差包装词 + 字面相近 + 多对一重组。\n"]
    for title, block, n in (("同样 67 条双标上（可以直接对比人与模型）", o["on_doubles"], o["n_doubles"]),
                            ("全部 300 条上（模型对）", o["on_all"], o["n_all"])):
        L += [f"## {title}\n", "| 比较 | 对不上的技能数 | " + " | ".join(NAMES[k] for k in KINDS) + " | **实质分歧** | 可机械解释（逐条 95% CI） |",
              "|---|---:|" + "---:|" * len(KINDS) + "---:|---|"]
        for k, v in block.items():
            s = v["share"]
            L.append(f"| {k} | {v['disagreeing_items']} | " + " | ".join(f"{s[x]:.1%}" for x in KINDS)
                     + f" | **{s['unresolved']:.1%}** | {v['explained_share']:.1%} {v['per_doc_explained_ci']} |")
        L.append("")
    ex = o["on_all"]["DeepSeek vs GLM"]["examples"]
    L.append("DeepSeek vs GLM 各类的例子：\n")
    for k in KINDS:
        if ex[k]:
            L.append(f"- {NAMES[k]}：" + "；".join(ex[k][:4]))
    io.open(os.path.join(OUT, "t39_disagreement_mechanism.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("已写出 artifacts/t39_disagreement_mechanism.{md,json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
