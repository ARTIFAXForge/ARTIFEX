# -*- coding: utf-8 -*-
"""E47 · 稳健性（看过 E21–E46 之后追加，计划改动 10）：把「实习」并入基准组「初级」，A1、A2 的配对差还在不在。

换厂商的模型判为实习的比例（4.4%）比基准尺子（1.6%）高，基准组「初级」的构成随之变化。这里把实习和初级合成一个基准组，
其余同 E21 的 M1（验证池、城市和行业固定效应、配对差的标准误），重算「中级」「高级及以上」的 GLM-5.3 − DeepSeek 和 4B − DeepSeek。
读法（跑之前写下）：
  - 「高级及以上」「中级」的 GLM-5.3 − DeepSeek 仍为负、95% 区间不含 0，记为「A1、A2 不依赖实习那条线」；
  - 并列报告 E21 的 M1（实习单列）作对照。
用法：python e47_merge_intern.py --dry | --final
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

TAG = "e47_merge_intern"
COLS = ("intermediate", "senior_plus")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args()
    elib.guard(TAG, a.final, a.dry)
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    pool = [r for r in panel if r["in_pool"] and all(elib.lv4(r["r"].get(k)) is not None for k in e21.RULERS)]
    y, lvs, _, fes = e21.prep(pool, a.dry)
    FE = [m for m in fes if m.shape[1]]
    fits = {}
    for m in e21.RULERS:
        lv = np.asarray(lvs[m])
        Z = np.column_stack([np.ones(len(y)), (lv == 2).astype(float), (lv == 3).astype(float)] + FE)   # 基准：实习 + 初级
        fits[m] = elib.fit(y, Z)
    k = Z.shape[1]
    res = {"tag": TAG, "dry": a.dry, "n": len(pool),
           "rulers": {m: {"r2": round(f[3], 4), **{c: elib.coef(f[0], f[1], 1 + j) for j, c in enumerate(COLS)}} for m, f in fits.items()},
           "diff_vs_ds_jul": {}}
    bb, _, Gb, _ = fits["ds_jul"]
    for m in ("glm53_pool", "b4_pool"):
        b, _, G, _ = fits[m]
        res["diff_vs_ds_jul"][m] = {c: elib.dstat(b[1 + j] - bb[1 + j], elib.diff_se(G, 1 + j, Gb, 1 + j, k)) for j, c in enumerate(COLS)}
    d = res["diff_vs_ds_jul"]["glm53_pool"]
    res["holds"] = bool(all(d[c]["d"] < 0 and d[c]["hi"] < 0 for c in COLS))
    jp, mp = elib.out_paths(TAG, a.dry)
    elib.write_json(jp, res)
    elib.write_text(mp, to_md(res))
    print(f"{'预演' if a.dry else '正式'}结果已写出：{os.path.relpath(mp, epaths.ECON)}")
    if not a.dry:
        print("sha256", elib.sha256_file(jp), os.path.basename(jp))
        print("sha256", elib.sha256_file(mp), os.path.basename(mp))
    return 0


def to_md(o: dict) -> str:
    N = epaths.RULER_NAMES
    f = lambda t: f"{t['d']:+.3f} [{t['lo']:+.3f}, {t['hi']:+.3f}]"  # noqa: E731
    L = ["# E47 · 把「实习」并入基准组：A1、A2 还在不在\n",
         f"> 由 `scripts/e47_merge_intern.py` 生成{'（预演：工资随机打乱，数字没有意义）' if o['dry'] else ''}。验证池 {o['n']:,} 条；基准组是「实习 + 初级」，其余同 E21 的 M1。"
         "看过 E21–E46 之后追加的稳健性检验（计划改动 10），读法写在脚本开头。\n",
         f"读法「GLM-5.3 − DeepSeek 的两个差都为负、区间不含 0」：{'成立' if o['holds'] else '**不成立**'}。\n",
         "| 尺子 | 中级 | 高级及以上 | R² |", "|---|---:|---:|---:|"]
    for m, r in o["rulers"].items():
        L.append(f"| {N.get(m, m)} | {r['intermediate']['b']:.3f} ({r['intermediate']['se']:.3f}) | {r['senior_plus']['b']:.3f} ({r['senior_plus']['se']:.3f}) | {r['r2']:.3f} |")
    for m, d in o["diff_vs_ds_jul"].items():
        L.append(f"| {N.get(m, m)} − DeepSeek | {f(d['intermediate'])} | {f(d['senior_plus'])} | |")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
