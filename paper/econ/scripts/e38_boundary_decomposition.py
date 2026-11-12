# -*- coding: utf-8 -*-
"""E38 · 探索性（看过 E21–E37 之后追加）：把换尺子带来的溢价差，拆到两条分界线上。

验证池里三把尺子都读出等级的招聘。以基准尺子（DeepSeek）的等级为起点，造两把「混合尺子」：
  只换下面的线：两把尺子的等级都在 {实习, 初级, 中级} 里时，用新尺子的等级；其余照旧（基准）
  只换上面的线：任一把尺子的等级是「高级及以上」时，用新尺子的等级；其余照旧
每把混合尺子各做一遍 M1，溢价相对基准的变化就是这条线单独的贡献；两条线合起来（= 新尺子）减去两者之和是交互项。
对新尺子分别做 GLM-5.3 和蒸馏 4B。区间用配对自助法（按招聘重抽 2,000 次）。
事先写下的预期：GLM-5.3 的「高级及以上」溢价下降主要来自上面那条线；4B 只挪了下面那条线，两条线的贡献都小。
用法：python e38_boundary_decomposition.py --dry | --final
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e21_pool_rulers as e21  # noqa: E402
import elib  # noqa: E402
import epaths  # noqa: E402

TAG = "e38_boundary_decomposition"
BOOT, SEED = 2000, 20261113
COLS = ((2, "intermediate"), (3, "senior_plus"))


def hybrids(base: np.ndarray, new: np.ndarray) -> dict:
    low = np.where((base <= 2) & (new <= 2), new, base)
    up = np.where((base == 3) | (new == 3), new, base)
    return {"base": base, "low": low, "up": up, "new": new}


def premia(y, lv, FE, idx=None):
    if idx is not None:
        y, lv, FE = y[idx], lv[idx], [m[idx] for m in FE]
    Z = np.column_stack([np.ones(len(y)), elib.level_matrix(lv)] + FE)
    b = np.linalg.pinv(Z.T @ Z) @ (Z.T @ y)
    return np.array([b[j] for j, _ in COLS])


def decompose(y, lvs: dict, FE, idx=None) -> np.ndarray:
    """返回 4 × 2：下面的线、上面的线、交互项、合计（相对基准的变化；列是中级、高级及以上）。"""
    p = {k: premia(y, v, FE, idx) for k, v in lvs.items()}
    low, up, tot = p["low"] - p["base"], p["up"] - p["base"], p["new"] - p["base"]
    return np.array([low, up, tot - low - up, tot])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args()
    elib.guard(TAG, a.final, a.dry)
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    pool = [r for r in panel if r["in_pool"] and all(elib.lv4(r["r"].get(k)) is not None for k in e21.RULERS)]
    y, lv, _, fes = e21.prep(pool, a.dry)
    FE = [m for m in fes if m.shape[1]]
    res = {"tag": TAG, "dry": a.dry, "n": len(pool), "boot": BOOT, "seed": SEED, "rulers": {}}
    parts = ("lower_boundary", "upper_boundary", "interaction", "total")
    for m in ("glm53_pool", "b4_pool"):
        h = hybrids(lv["ds_jul"], lv[m])
        moved = {"lower_boundary": int(np.sum(h["low"] != h["base"])), "upper_boundary": int(np.sum(h["up"] != h["base"]))}
        point = decompose(y, h, FE)
        draws = np.array([decompose(y, h, FE, i) for i in elib.boot(len(y), BOOT, SEED)])
        out = {"moved_postings": moved}
        for c, (_, name) in enumerate(COLS):
            out[name] = {}
            for r_, part in enumerate(parts):
                lo, hi = elib.pct_ci(draws[:, r_, c])
                out[name][part] = {"d": round(float(point[r_, c]), 4), "ci95": [round(lo, 4), round(hi, 4)]}
            tot = point[3, c]
            out[name]["share_upper"] = round(float(point[1, c] / tot), 3) if tot else None
            out[name]["share_lower"] = round(float(point[0, c] / tot), 3) if tot else None
        res["rulers"][m] = out
    jp, mp = elib.out_paths(TAG, a.dry)
    elib.write_json(jp, res)
    N, f = epaths.RULER_NAMES, elib.fmt
    cn = {"lower_boundary": "只换下面的线（实习 / 初级 / 中级之间）", "upper_boundary": "只换上面的线（进出「高级及以上」）",
          "interaction": "交互项", "total": "合计（= 新尺子 − 基准）"}
    L = ["# E38 · 探索性：把换尺子带来的溢价差拆到两条分界线上\n", elib.banner(a.dry),
         f"> 由 `scripts/e38_boundary_decomposition.py` 生成。验证池 {res['n']:,} 条；以基准尺子为起点。看过 E21–E37 之后追加，探索性。方括号里是配对自助法的 95% 区间。\n"]
    for m, o in res["rulers"].items():
        L += [f"## {N[m]} 相对基准\n", f"改判的招聘：下面的线 {o['moved_postings']['lower_boundary']:,} 条，上面的线 {o['moved_postings']['upper_boundary']:,} 条。\n",
              "| 部分 | 「中级」溢价的变化 | 「高级及以上」溢价的变化 |", "|---|---|---|"]
        for part in parts:
            ci, cs = o["intermediate"][part], o["senior_plus"][part]
            L.append(f"| {cn[part]} | {f(ci['d'], sign=True)} [{f(ci['ci95'][0], sign=True)}, {f(ci['ci95'][1], sign=True)}] | "
                     f"{f(cs['d'], sign=True)} [{f(cs['ci95'][0], sign=True)}, {f(cs['ci95'][1], sign=True)}] |")
        L.append("")
    elib.write_text(mp, "\n".join(L))
    print(f"{'预演' if a.dry else '正式'}结果已写出：{os.path.relpath(mp, epaths.ECON)}")
    if not a.dry:
        print("sha256", elib.sha256_file(jp), os.path.basename(jp))
        print("sha256", elib.sha256_file(mp), os.path.basename(mp))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
