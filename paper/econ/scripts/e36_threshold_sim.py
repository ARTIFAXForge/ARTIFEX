# -*- coding: utf-8 -*-
"""E36 · 机制的模拟（合成数据，不涉及真实工资）：分界线移动时，分档溢价变，按排序换算的梯度基本不变。

设定：每条招聘有一个潜在的资历 s ~ N(0, 1)，log 月薪 y = 9 + 0.34 s + 噪声（标准差 0.35）；0.34 是为了让「基准」切法下的高级溢价约等于真实值 0.76（只校准这一个数）。
每把尺子读到的是 s 加上自己的读数误差（标准差 0.5，两把独立的尺子读数相关约 0.8，和真实数据里两把尺子等级的排序相关 0.78 接近），
再按各自的分界线切成四档。分界线按真实数据里三把尺子的等级占比设定：
  基准（DeepSeek）1.6 / 35.5 / 48.4 / 14.5；换厂商（GLM-5.3）4.4 / 42.7 / 31.3 / 21.6；
  蒸馏的后继：读数 = 基准的读数 + 小误差（标准差 0.1），占比 1.2 / 42.4 / 41.4 / 15.0。
另做两组扫描：只挪「高级及以上」的分界线（占比 5%–35%），只挪「初级」和「中级」之间的分界线（初级占比 20%–55%）。
输出 outputs/e36_threshold_sim.{json,md}。用法：python e36_threshold_sim.py
"""
from __future__ import annotations

import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import elib  # noqa: E402
import epaths  # noqa: E402

SEED, N = 20261113, 20000
BETA, SIGMA_Y, SIGMA_READ = 0.34, 0.35, 0.5          # BETA 取使「基准」切法下的高级溢价约等于真实值 0.76
SHARES = {"ds_jul": (0.016, 0.355, 0.484, 0.145), "glm53_pool": (0.044, 0.427, 0.313, 0.216), "b4_pool": (0.012, 0.424, 0.414, 0.150)}


def cut(r: np.ndarray, shares) -> np.ndarray:
    qs = np.quantile(r, np.cumsum(shares)[:-1])
    return np.searchsorted(qs, r, side="right")


def ridit(lv: np.ndarray) -> np.ndarray:
    p = np.array([(lv == k).mean() for k in range(4)])
    return (np.concatenate([[0.0], np.cumsum(p)[:-1]]) + p / 2)[lv]


def estimates(y: np.ndarray, lv: np.ndarray) -> dict:
    Z = np.column_stack([np.ones(len(y)), elib.level_matrix(lv)])
    b = np.linalg.lstsq(Z, y, rcond=None)[0]
    R = np.column_stack([np.ones(len(y)), ridit(lv)])
    g = np.linalg.lstsq(R, y, rcond=None)[0]
    return {"intermediate": round(float(b[2]), 4), "senior_plus": round(float(b[3]), 4), "ridit_slope": round(float(g[1]), 4)}


def main() -> int:
    rng = np.random.default_rng(SEED)
    s = rng.standard_normal(N)
    y = 9.0 + BETA * s + rng.normal(0, SIGMA_Y, N)
    read = {"ds_jul": s + rng.normal(0, SIGMA_READ, N), "glm53_pool": s + rng.normal(0, SIGMA_READ, N)}
    read["b4_pool"] = read["ds_jul"] + rng.normal(0, 0.1, N)
    lvs = {m: cut(read[m], SHARES[m]) for m in SHARES}
    res = {"seed": SEED, "N": N, "beta": BETA, "sigma_y": SIGMA_Y, "sigma_read": SIGMA_READ,
           "corr_ds_glm": round(float(np.corrcoef(read["ds_jul"], read["glm53_pool"])[0, 1]), 3),
           "rulers": {m: {**estimates(y, lvs[m]), "shares": SHARES[m]} for m in SHARES}}
    # 扫描一：只挪「高级及以上」的线（基准尺子的读数，实习 1.6%、初级 35.5% 不变）
    res["sweep_senior"] = []
    for top in np.arange(0.05, 0.351, 0.025):
        sh = (0.016, 0.355, 1 - 0.016 - 0.355 - top, top)
        res["sweep_senior"].append({"senior_share": round(float(top), 3), **estimates(y, cut(read["ds_jul"], sh))})
    # 扫描二：只挪「初级 / 中级」之间的线（实习 1.6%、高级及以上 14.5% 不变）
    res["sweep_junior"] = []
    for jun in np.arange(0.20, 0.551, 0.025):
        sh = (0.016, jun, 1 - 0.016 - jun - 0.145, 0.145)
        res["sweep_junior"].append({"junior_share": round(float(jun), 3), **estimates(y, cut(read["ds_jul"], sh))})
    elib.write_json(os.path.join(epaths.OUT, "e36_threshold_sim.json"), res)

    N_ = epaths.RULER_NAMES
    L = ["# E36 · 机制的模拟：分界线移动时，分档溢价变，按排序换算的梯度基本不变\n",
         "> 由 `scripts/e36_threshold_sim.py` 生成。**合成数据**，不涉及真实工资。设定见脚本开头。\n",
         f"潜在资历每高一个标准差，log 月薪高 {BETA}；两把独立尺子读数的相关是 {res['corr_ds_glm']}。\n",
         "## 一、按真实数据里三把尺子的等级占比切档\n",
         "| 尺子（按其占比切档） | 中级 | 高级及以上 | 按排序换算的梯度 |", "|---|---:|---:|---:|"]
    for m, v in res["rulers"].items():
        L.append(f"| {N_[m]} | {v['intermediate']:+.3f} | {v['senior_plus']:+.3f} | {v['ridit_slope']:+.3f} |")
    L += ["", "## 二、只挪「高级及以上」的线（同一把尺子的读数）\n", "| 高级及以上的占比 | 中级 | 高级及以上 | 按排序换算的梯度 |", "|---:|---:|---:|---:|"]
    L += [f"| {100 * v['senior_share']:.1f}% | {v['intermediate']:+.3f} | {v['senior_plus']:+.3f} | {v['ridit_slope']:+.3f} |" for v in res["sweep_senior"]]
    L += ["", "## 三、只挪「初级 / 中级」之间的线\n", "| 初级的占比 | 中级 | 高级及以上 | 按排序换算的梯度 |", "|---:|---:|---:|---:|"]
    L += [f"| {100 * v['junior_share']:.1f}% | {v['intermediate']:+.3f} | {v['senior_plus']:+.3f} | {v['ridit_slope']:+.3f} |" for v in res["sweep_junior"]]
    ss, sj = res["sweep_senior"], res["sweep_junior"]
    rng_s = (min(v["senior_plus"] for v in ss), max(v["senior_plus"] for v in ss))
    rng_r = (min(v["ridit_slope"] for v in ss + sj), max(v["ridit_slope"] for v in ss + sj))
    L += ["", f"高级及以上的占比从 5% 挪到 35%，「高级及以上」的溢价从 {rng_s[1]:+.3f} 变到 {rng_s[0]:+.3f}；"
          f"两组扫描里按排序换算的梯度一直在 {rng_r[0]:+.3f} 到 {rng_r[1]:+.3f} 之间。"]
    elib.write_text(os.path.join(epaths.OUT, "e36_threshold_sim.md"), "\n".join(L))
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
