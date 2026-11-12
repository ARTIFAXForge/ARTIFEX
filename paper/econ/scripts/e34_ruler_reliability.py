# -*- coding: utf-8 -*-
"""E34 · 尺子本身的信度：盲标样本上，各把尺子（含人工）两两之间的等级一致率和 κ。不涉及工资。

只用每把尺子都读出等级的招聘（同 E22 的十把尺子）。重点看四类配对：
  同一模型跑两次（GLM-5.3 第 1 次 对 第 2 次）
  同名更新（DeepSeek 7 月 对 11 月）
  换厂商（DeepSeek 7 月 对 GLM-5.3 第 1 次）
  两位标注员（双标的招聘，条数另计）
等级按四档（实习、初级、中级、高级及以上）。用法：python e34_ruler_reliability.py
"""
from __future__ import annotations

import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e22_t5_blind as e22  # noqa: E402
import elib  # noqa: E402
import epaths  # noqa: E402

KEY = [("glm53_r1", "glm53_r2", "同一模型跑两次（GLM-5.3）"), ("ds_jul", "ds_nov", "同名更新（DeepSeek 7 月 → 11 月）"),
       ("ds_nov", "ds_nov_nothink", "同一模型名，开不开思考（DeepSeek 11 月）"), ("glm47_r1", "glm53_r1", "同厂商升级（GLM-4.7 → GLM-5.3）"),
       ("ds_jul", "glm53_r1", "换厂商（DeepSeek 7 月 → GLM-5.3）"), ("ds_jul", "b4_r1", "蒸馏的后继（DeepSeek 7 月 → 4B）"),
       ("glm53_r1", "glm53_newpipe", "流程升级（GLM-5.3）"), ("glm53_deflevel", "glm47_deflevel", "两个模型都补等级定义（GLM-5.3 对 GLM-4.7）"),
       ("glm53_r1", "glm47_r1", "两个模型都不补定义（GLM-5.3 对 GLM-4.7）")]


def main() -> int:
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    rulers = ("human",) + e22.RULERS
    rows = [r for r in panel if r["in_t5"] and all(e22.lv_of(r, m) is not None for m in rulers)]
    lv = {m: [e22.lv_of(r, m) for r in rows] for m in rulers}
    mat = {a: {b: e22.kappa(lv[a], lv[b]) for b in rulers} for a in rulers}
    dbl = [r for r in panel if r["in_t5"] and len(r.get("human") or []) >= 2]
    hh = [(elib.lv4(r["human"][0]), elib.lv4(r["human"][1])) for r in dbl]
    hh = [(a, b) for a, b in hh if a is not None and b is not None]
    res = {"n": len(rows), "key_pairs": [{"a": a, "b": b, "label": lab, "agreement": mat[a][b][0], "kappa": mat[a][b][1]} for a, b, lab in KEY],
           "human_vs_human": {"n": len(hh), "agreement": e22.kappa([a for a, _ in hh], [b for _, b in hh])[0],
                              "kappa": e22.kappa([a for a, _ in hh], [b for _, b in hh])[1]},
           "human_vs_models": {m: {"agreement": mat["human"][m][0], "kappa": mat["human"][m][1]} for m in e22.RULERS},
           "matrix_agreement": {a: {b: mat[a][b][0] for b in rulers} for a in rulers}}
    elib.write_json(os.path.join(epaths.OUT, "e34_ruler_reliability.json"), res)
    N, f = epaths.RULER_NAMES, elib.fmt
    L = ["# E34 · 尺子本身的信度：等级的两两一致率（不涉及工资）\n",
         f"> 由 `scripts/e34_ruler_reliability.py` 生成。盲标样本里每把尺子都读出等级的 {len(rows)} 条；等级按四档。\n",
         "| 配对 | 一致率 | κ |", "|---|---:|---:|"]
    for p in res["key_pairs"]:
        L.append(f"| {p['label']} | {f(p['agreement'])} | {f(p['kappa'])} |")
    h = res["human_vs_human"]
    L += [f"| 两位标注员（双标的 {h['n']} 条） | {f(h['agreement'])} | {f(h['kappa'])} |", "",
          "## 各把尺子与人工盲标\n", "| 尺子 | 一致率 | κ |", "|---|---:|---:|"]
    L += [f"| {N[m]} | {f(v['agreement'])} | {f(v['kappa'])} |" for m, v in res["human_vs_models"].items()]
    L += ["", "## 两两一致率矩阵\n", "| | " + " | ".join(N[m] for m in rulers) + " |", "|---|" + "---:|" * len(rulers)]
    for a in rulers:
        L.append(f"| {N[a]} | " + " | ".join(f(res['matrix_agreement'][a][b], 2) for b in rulers) + " |")
    elib.write_text(os.path.join(epaths.OUT, "e34_ruler_reliability.md"), "\n".join(L))
    print("\n".join(L[:16]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
