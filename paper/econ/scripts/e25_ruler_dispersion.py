# -*- coding: utf-8 -*-
"""E25 · 探索性（看过 E21–E24 之后追加）：十把尺子之间，哪种汇总量更稳——分档的溢价，还是按排序换算的梯度。

盲标样本里每把尺子都读出等级的招聘（加权，模型同 E22）。对人工和十把尺子各算三个量：
「中级」溢价、「高级及以上」溢价（M1 的系数）、ridit 斜率（同 E24）。
十把模型尺子之间的离散程度用「标准差 ÷ 人工的对应值」衡量（相对离散度）。
D = 「高级及以上」溢价的相对离散度 − ridit 斜率的相对离散度；自助法（按招聘重抽 2,000 次）给区间。
事先约定的读法：D 的区间全在 0 以上，读作「按排序换算的梯度比分档溢价更不受尺子影响」；否则不下这个结论。
用法：python e25_ruler_dispersion.py --dry | --final
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e22_t5_blind as e22  # noqa: E402
import e24_rank_gradient as e24  # noqa: E402
import elib  # noqa: E402
import epaths  # noqa: E402

TAG = "e25_ruler_dispersion"
BOOT, SEED = 2000, 20261112


def beta(y, Z, w):
    Zw = Z * w[:, None]
    return np.linalg.pinv(Z.T @ Zw) @ (Zw.T @ y)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args()
    elib.guard(TAG, a.final, a.dry)
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    sampled = [r for r in panel if r["in_t5"]]
    rulers = ("human",) + e22.RULERS
    rows = [r for r in sampled if all(e22.lv_of(r, m) is not None for m in rulers)]
    y = elib.outcome(np.array([r["y"] for r in rows], float), a.dry)
    w = e22.weights(rows, sampled)
    FE = [m for m in e22.fes_of(rows) if m.shape[1]]
    lv = {m: np.array([e22.lv_of(r, m) for r in rows]) for m in rulers}

    def stats(idx):
        """每把尺子的 (中级溢价, 高级及以上溢价, ridit 斜率)。ridit 在重抽的样本里重新算。"""
        out = {}
        fe = [m[idx] for m in FE]
        for m in rulers:
            l_ = lv[m][idx]
            b1 = beta(y[idx], np.column_stack([np.ones(len(idx)), elib.level_matrix(l_)] + fe), w[idx])
            b2 = beta(y[idx], np.column_stack([np.ones(len(idx)), e24.ridit(l_)] + fe), w[idx])
            out[m] = (b1[2], b1[3], b2[1])
        return out

    def dispersion(s):
        arr = np.array([s[m] for m in e22.RULERS])          # 10 × 3
        rel = arr.std(axis=0, ddof=1) / np.abs(np.array(s["human"]))
        return rel                                           # 中级、高级及以上、ridit

    point = stats(np.arange(len(rows)))
    rel = dispersion(point)
    draws = np.array([dispersion(stats(i)) for i in elib.boot(len(rows), BOOT, SEED)])
    d_senior = draws[:, 1] - draws[:, 2]
    d_inter = draws[:, 0] - draws[:, 2]
    res = {"tag": TAG, "dry": a.dry, "n": len(rows), "boot": BOOT,
           "rulers": {m: {"intermediate": round(float(v[0]), 4), "senior_plus": round(float(v[1]), 4), "ridit_slope": round(float(v[2]), 4)}
                      for m, v in point.items()},
           "relative_sd": {"intermediate": round(float(rel[0]), 4), "senior_plus": round(float(rel[1]), 4), "ridit_slope": round(float(rel[2]), 4)},
           "range": {k: [round(float(min(point[m][j] for m in e22.RULERS)), 4), round(float(max(point[m][j] for m in e22.RULERS)), 4)]
                     for j, k in enumerate(("intermediate", "senior_plus", "ridit_slope"))},
           "D_senior_minus_ridit": {"D": round(float(rel[1] - rel[2]), 4), "ci95": [round(x, 4) for x in elib.pct_ci(d_senior)],
                                    "share_boot_positive": round(float(np.mean(d_senior > 0)), 3)},
           "D_intermediate_minus_ridit": {"D": round(float(rel[0] - rel[2]), 4), "ci95": [round(x, 4) for x in elib.pct_ci(d_inter)],
                                          "share_boot_positive": round(float(np.mean(d_inter > 0)), 3)}}
    jp, mp = elib.out_paths(TAG, a.dry)
    elib.write_json(jp, res)
    elib.write_text(mp, to_md(res))
    print(f"{'预演' if a.dry else '正式'}结果已写出：{os.path.relpath(mp, epaths.ECON)}")
    if not a.dry:
        print("sha256", elib.sha256_file(jp), os.path.basename(jp))
        print("sha256", elib.sha256_file(mp), os.path.basename(mp))
    return 0


def to_md(o: dict) -> str:
    N, f = epaths.RULER_NAMES, elib.fmt
    L = ["# E25 · 探索性：十把尺子之间，分档溢价和按排序换算的梯度哪个更稳\n", elib.banner(o["dry"]),
         f"> 由 `scripts/e25_ruler_dispersion.py` 生成。盲标样本里每把尺子都读出等级的 {o['n']} 条，加权。看过 E21–E24 之后追加，探索性。\n",
         "| 尺子 | 「中级」溢价 | 「高级及以上」溢价 | ridit 斜率 |", "|---|---:|---:|---:|"]
    for m, v in o["rulers"].items():
        L.append(f"| {N[m]} | {f(v['intermediate'], sign=True)} | {f(v['senior_plus'], sign=True)} | {f(v['ridit_slope'], sign=True)} |")
    r, g = o["relative_sd"], o["range"]
    L += [f"| **十把模型尺子的范围** | {f(g['intermediate'][0], sign=True)} 到 {f(g['intermediate'][1], sign=True)} | {f(g['senior_plus'][0], sign=True)} 到 {f(g['senior_plus'][1], sign=True)} | {f(g['ridit_slope'][0], sign=True)} 到 {f(g['ridit_slope'][1], sign=True)} |",
          f"| **相对离散度**（标准差 ÷ 人工的值） | {100 * r['intermediate']:.1f}% | {100 * r['senior_plus']:.1f}% | {100 * r['ridit_slope']:.1f}% |", ""]
    for key, lab in (("D_senior_minus_ridit", "「高级及以上」溢价"), ("D_intermediate_minus_ridit", "「中级」溢价")):
        d = o[key]
        L.append(f"- {lab}的相对离散度 − ridit 斜率的相对离散度：{100 * d['D']:+.1f} 个百分点，自助法 95% 区间 [{100 * d['ci95'][0]:+.1f}, {100 * d['ci95'][1]:+.1f}]（{100 * d['share_boot_positive']:.0f}% 的重抽里大于 0）。")
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())
