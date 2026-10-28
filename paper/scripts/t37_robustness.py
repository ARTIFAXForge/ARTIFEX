# -*- coding: utf-8 -*-
"""T37 · T5 测试集上结论的稳健性：轮流去掉一位标注员；4B 与 DeepSeek 的等价检验（TOST）

测量论文对人工标注的要求是「结论不依赖某一个人」。这里做两件事：
  一、轮流去掉一位标注员：每次把某位标注员作首标的那些岗位整个去掉，重算各模型的领域准确率、等级准确率、技能 F1，
      看各模型的排序和差异是否改变。只对作首标 ≥ 10 条的标注员做。
  二、等价检验（TOST）：T17 只说了「4B 与 DeepSeek 没有显著差异」；这里给出差异的 90% 置信区间（配对 bootstrap），
      回答「差距最多有多大」：区间整个落在 ±δ 内即在 δ 的容差下等价，并报出能宣称等价的最小 δ。

口径与 T17 完全相同（复用 t17_eval_t5.py 的读入、首标规则、技能规范化）。
按约定，逐个账号的数只留在本机（写到 git 忽略的 data/annotation_results/），报告里只放各次去掉后的范围。
用法（在 paper/ 下，用后端的 Python）：
  python scripts/t37_robustness.py --export data/annotation_results/T5_export_20261028-2256.json
"""
from __future__ import annotations

import argparse
import collections
import importlib.util
import io
import json
import os
import random
import sys

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
OUT = paths.ARTIFACTS
LOCAL = os.path.join(W, "data", "annotation_results")      # git 忽略：逐个账号的数只放这里
B_REPS, SEED, MIN_PRIMARY = 4000, 20261029, 10

_spec = importlib.util.spec_from_file_location("t17", os.path.join(W, "scripts", "t17_eval_t5.py"))
t17 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(t17)


def per_doc(primary: dict, rows: dict, ids) -> dict:
    """每条岗位上：领域对不对、等级对不对（人工选了证据不足的不算）、技能的逐条 F1。"""
    out = {}
    for i in ids:
        g, p = primary[i], rows[i]
        out[i] = {"field": (g.get("field") == p.get("field")) if g.get("field") else None,
                  "level": (g.get("level") == p.get("level")) if g.get("level") in t17.ORDER else None,
                  "f1": t17.doc_f1(g["skills"], p["_skills"])}
    return out


def summary(pd: dict) -> dict:
    f = [v["field"] for v in pd.values() if v["field"] is not None]
    lv = [v["level"] for v in pd.values() if v["level"] is not None]
    return {"n": len(pd), "field_acc": round(sum(f) / len(f), 4) if f else None,
            "level_acc": round(sum(lv) / len(lv), 4) if lv else None,
            "skill_f1_doc_mean": round(sum(v["f1"] for v in pd.values()) / len(pd), 4)}


def paired_ci(a: dict, b: dict, key: str, rng, level=0.90):
    ids = [i for i in a if i in b and a[i][key] is not None and b[i][key] is not None]
    d = [float(b[i][key]) - float(a[i][key]) for i in ids]
    if not d:
        return None
    bs = sorted(sum(d[rng.randrange(len(d))] for _ in d) / len(d) for _ in range(B_REPS))
    lo, hi = bs[int((1 - level) / 2 * (B_REPS - 1))], bs[int((1 + level) / 2 * (B_REPS - 1))]
    return {"n": len(d), "mean_diff": round(sum(d) / len(d), 4), "ci90": [round(lo, 4), round(hi, 4)],
            "smallest_equivalence_margin": round(max(abs(lo), abs(hi)), 4)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--export", required=True)
    a = ap.parse_args()
    gold = t17.parse_export(a.export)
    preds = {k: v for k, v in t17.load_predictions().items()}
    primary = {rid: anns[0] for rid, anns in gold.items()}
    who = {rid: str(anns[0].get("annotator")) for rid, anns in gold.items()}
    models = sorted(preds)
    full = {m: per_doc(primary, preds[m], sorted(set(primary) & set(preds[m]))) for m in models}
    o = {"models": models, "full": {m: summary(full[m]) for m in models}, "loao": {}, "tost": {}}

    counts = collections.Counter(who.values())
    local = {}
    for u, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        if n < MIN_PRIMARY:
            continue
        keep = {i for i in primary if who[i] != u}
        local[u] = {"n_primary": n, **{m: summary({i: v for i, v in full[m].items() if i in keep}) for m in models}}
    # 报告里只放范围（逐个账号的数留在本机）
    for m in models:
        rng_ = {}
        for k in ("field_acc", "level_acc", "skill_f1_doc_mean"):
            vals = [local[u][m][k] for u in local if local[u][m][k] is not None]
            rng_[k] = [min(vals), max(vals)] if vals else None
        o["loao"][m] = rng_
    # 各次去掉一位标注员后，模型排序是否改变
    orders = collections.Counter()
    for u in local:
        for k in ("field_acc", "level_acc", "skill_f1_doc_mean"):
            orders[(k, tuple(sorted(models, key=lambda m: -(local[u][m][k] or 0))))] += 1
    o["loao_rank_orders"] = {k: [{"order": list(order), "times": c} for (kk, order), c in orders.items() if kk == k]
                             for k in ("field_acc", "level_acc", "skill_f1_doc_mean")}
    o["loao_annotators"] = len(local)

    rng = random.Random(SEED)
    for i, x in enumerate(models):
        for y in models[i + 1:]:
            o["tost"][f"{x} vs {y}"] = {k: paired_ci(full[x], full[y], k, rng) for k in ("field", "level", "f1")}

    os.makedirs(LOCAL, exist_ok=True)
    json.dump(local, io.open(os.path.join(LOCAL, "t37_loao_by_annotator.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(o, io.open(os.path.join(OUT, "t37_robustness.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    L = ["# T37 · T5 测试集上结论的稳健性\n",
         "> 由 `scripts/t37_robustness.py` 生成，口径与 T17 相同。逐个标注员的数只留在本机（`data/annotation_results/t37_loao_by_annotator.json`），这里只放范围。\n",
         "## 一、轮流去掉一位标注员\n",
         f"对作首标 ≥ {MIN_PRIMARY} 条的 {o['loao_annotators']} 位标注员，每次去掉其中一位作首标的全部岗位重算。\n",
         "| 模型 | 全部：领域 / 等级 / 技能 F1 | 去掉一位后的范围：领域 | 等级 | 技能 F1 |", "|---|---|---|---|---|"]
    for m in models:
        f, r = o["full"][m], o["loao"][m]
        cell = lambda v: f"{v[0]:.3f}–{v[1]:.3f}" if v else "—"       # noqa: E731
        L.append(f"| {m} | {f['field_acc']:.3f} / {f['level_acc']:.3f} / {f['skill_f1_doc_mean']:.3f} | "
                 f"{cell(r['field_acc'])} | {cell(r['level_acc'])} | {cell(r['skill_f1_doc_mean'])} |")
    L.append("\n各次去掉一位后，模型的排序（从高到低）出现的次数：\n")
    for k, lst in o["loao_rank_orders"].items():
        L.append(f"- {k}：" + "；".join(f"{' > '.join(x['order'])}（{x['times']} 次）" for x in lst))
    L += ["\n## 二、两两之间差距最多有多大（配对 bootstrap 的 90% 置信区间；TOST）\n",
          "区间整个落在 ±δ 之内，即可在容差 δ 下宣称两者等价；「最小等价容差」就是能这样宣称的最小 δ。差值为后者减前者。\n",
          "| 比较 | 领域准确率差 [90% CI] | 最小等价容差 | 等级准确率差 [90% CI] | 最小等价容差 | 逐条技能 F1 差 [90% CI] | 最小等价容差 |",
          "|---|---|---:|---|---:|---|---:|"]
    for k, v in o["tost"].items():
        cells = []
        for key in ("field", "level", "f1"):
            x = v[key]
            cells += [f"{x['mean_diff']:+.3f} [{x['ci90'][0]:+.3f}, {x['ci90'][1]:+.3f}]", f"{x['smallest_equivalence_margin']:.3f}"] if x else ["—", "—"]
        L.append(f"| {k} | " + " | ".join(cells) + " |")
    io.open(os.path.join(OUT, "t37_robustness.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("已写出 artifacts/t37_robustness.{md,json}（逐个标注员的数在 data/annotation_results/，不进库）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
