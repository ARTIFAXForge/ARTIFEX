# -*- coding: utf-8 -*-
"""E48 · 经济意义的换算（描述性，不是检验）：两把尺子的「高级及以上」溢价，折成每月多少元。

参照：验证池里基准尺子（DeepSeek 7 月存档）判为初级的招聘，月薪（区间中点）的中位数 w0。
隐含的高级岗位月薪 = w0 × exp(β)，β 取 E21 的 M1（已登记的结果）里各把尺子的「高级及以上」系数；
两把尺子之差 = w0 × [exp(β_基准) − exp(β_换厂商)]。系数是条件相关，这里只是把对数点换成元，便于理解大小。
用法：python e48_magnitude.py   → 写 outputs/e48_magnitude.{md,json}
"""
from __future__ import annotations

import io
import json
import math
import os
import statistics
import sys

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e21_pool_rulers as e21  # noqa: E402
import elib  # noqa: E402
import epaths  # noqa: E402


def main() -> int:
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    pool = [r for r in panel if r["in_pool"] and all(elib.lv4(r["r"].get(k)) is not None for k in e21.RULERS)]
    junior = [math.exp(r["y"]) for r in pool if elib.lv4(r["r"]["ds_jul"]) == 1]
    w0 = statistics.median(junior)
    m1 = json.load(io.open(os.path.join(epaths.OUT, "e21_pool_rulers.json"), encoding="utf-8"))["M1"]["rulers"]
    b = {m: m1[m]["senior_plus"]["b"] for m in e21.RULERS}
    implied = {m: w0 * math.exp(v) for m, v in b.items()}
    res = {"n_junior_baseline": len(junior), "w0_median_junior": round(w0), "beta_senior_plus": b,
           "implied_senior_wage": {m: round(v) for m, v in implied.items()},
           "diff_glm53_vs_ds": round(implied["ds_jul"] - implied["glm53_pool"]),
           "diff_b4_vs_ds": round(implied["ds_jul"] - implied["b4_pool"])}
    elib.write_json(os.path.join(epaths.OUT, "e48_magnitude.json"), res)
    N = epaths.RULER_NAMES
    L = ["# E48 · 经济意义的换算：「高级及以上」溢价折成每月多少元\n",
         "> 由 `scripts/e48_magnitude.py` 生成。描述性，不是检验；系数取已登记的 E21（M1）。\n",
         f"参照：验证池里基准尺子判为初级的 {res['n_junior_baseline']:,} 条招聘，月薪中位数 {res['w0_median_junior']:,} 元。\n",
         "| 尺子 | 「高级及以上」系数 | 隐含的高级岗位月薪（元） |", "|---|---:|---:|"]
    for m in e21.RULERS:
        L.append(f"| {N.get(m, m)} | {b[m]:.3f} | {res['implied_senior_wage'][m]:,} |")
    L += ["", f"基准与换厂商之差：每月约 {res['diff_glm53_vs_ds']:,} 元；基准与蒸馏后继之差：每月约 {res['diff_b4_vs_ds']:,} 元。", ""]
    elib.write_text(os.path.join(epaths.OUT, "e48_magnitude.md"), "\n".join(L))
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
