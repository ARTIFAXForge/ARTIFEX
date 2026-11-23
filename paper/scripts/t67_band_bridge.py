# -*- coding: utf-8 -*-
"""T67 · 按旧尺子的不确定程度抽桥接样本（门槛带抽样）

按 artifacts/t67_band_bridge_plan.md 执行，只分析一次，真跑必须加 --final。
数据：T66 的 19 次运行（data/goemotions/t66/runs/）和样本（data/goemotions/t66/t66_pool.jsonl 的前 10,000 条）。
读数据、门槛对齐（match_tau）、T66 的方差公式都直接调用 scripts/t66_criterion.py，均匀抽样时与 T66 逐位相同。

用法（在 paper/ 下）：
  python scripts/t67_band_bridge.py --self-test
  python scripts/t67_band_bridge.py --final        写 artifacts/t67_band_bridge.{md,json}
"""
from __future__ import annotations

import argparse
import datetime
import importlib.util
import io
import json
import math
import os
import sys

import numpy as np

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t66 = _load("t66", "t66_criterion.py")
t32 = t66.t32
LABELS, K, SWITCHES, OK = t66.LABELS, t66.K, t66.SWITCHES, t66.OK
SIZES = (1000, 2000, 5000, None)            # None = 全部 10,000 条
FRACS = (0.05, 0.1, 0.3)
FOCUS_FRACS = (0.1, 0.3)
R_SPLITS, SEED_SPLIT = 200, 20261125
R_PLANT, SEED_PLANT = 100, 20261126
ALPHA = 0.2
MIN_EVENTS = t32.MIN_BRIDGE_EVENTS          # 10
Z95 = 1.959964
DESIGNS = ("uniform", "band")
EST = ("thr", "ppi")


# ---------------------------------------------------------------- 抽样设计

def uncertainty(DA: np.ndarray) -> np.ndarray:
    """u_i = √(Σ_l p(1 − p))，p = sigmoid(d_A)，28 个类别求和。"""
    p = 1.0 / (1.0 + np.exp(-DA))
    return np.sqrt((p * (1.0 - p)).sum(1))


def inclusion_probs(u: np.ndarray, n: int, alpha: float = ALPHA) -> np.ndarray:
    """π_i = min(1, c·[(1 − α)·u_i/ū + α])，二分法定 c，使 Σπ = n。"""
    N = len(u)
    if n >= N:
        return np.ones(N)
    ub = float(u.mean())
    base = (1 - alpha) * (u / ub if ub > 0 else np.ones(N)) + alpha
    lo, hi = 0.0, 1.0 / float(base.min())     # c = hi 时所有 π = 1，和为 N ≥ n
    for _ in range(200):
        mid = (lo + hi) / 2
        if np.minimum(1.0, mid * base).sum() < n:
            lo = mid
        else:
            hi = mid
    return np.minimum(1.0, hi * base)


def draw_uniform(rng, N: int, n: int):
    idx = np.sort(rng.choice(N, n, replace=False))
    return idx, np.full(n, n / N)


def draw_band(rng, pi: np.ndarray):
    idx = np.flatnonzero(rng.random(len(pi)) < pi)
    return idx, pi[idx]


# ---------------------------------------------------------------- 两种估计

def match_tau_w(scores: np.ndarray, a: np.ndarray, w: np.ndarray) -> float:
    """S 上 B 的门槛：取 B 分数最高的前 k 条，使其权重和最接近 S 上 A 正例的权重和（并列取较小的 k）。
    权重相等时与 t66.match_tau 相同。"""
    m = len(scores)
    if m == 0:
        return 0.0
    target = float((w * a).sum())
    order = np.argsort(-scores, kind="stable")
    s = scores[order]
    cw = np.concatenate([[0.0], np.cumsum(w[order])])
    k = int(np.argmin(np.abs(cw - target)))
    if k <= 0:
        return float(s[0]) + 1.0
    if k >= m:
        return float(s[-1]) - 1.0
    return float((s[k - 1] + s[k]) / 2)


def _pool(x1, N1, x2, N2):
    return float(np.clip((x1 * N1 + x2 * N2) / (N1 + N2), 0.5 / (N1 + N2), 1 - 0.5 / (N1 + N2)))


def thr_one(a_s, d_s, pi, qa1, d2, N1, N2):
    """门槛对齐（A 的刻度）。返回 (Δ̂, z, V_S)。均匀时 V_S = T66 的 (1 − f)·r̂/n。"""
    w = 1.0 / pi
    tau = match_tau_w(d_s, a_s, w)
    q2 = float((d2 > tau).mean())
    m = len(d_s)
    D = ((d_s > tau) != (a_s == 1)).astype(float)
    g = (1.0 - pi) / pi ** 2
    Nh = float(w.sum())
    vs = (m / (m + 2)) * (float((g * D).sum()) + float(g.mean())) / Nh ** 2
    pool = _pool(qa1, N1, q2, N2)
    est = q2 - qa1
    return est, est / math.sqrt(pool * (1 - pool) * (1 / N1 + 1 / N2) + vs), vs


def ppi_one(a_s, b_s, pi, qa1, qb2, N1, N2):
    """PPI 桥接（B 的刻度，λ = 1，Hájek 加权）。返回 (Δ̂, z, V_S)。"""
    w = 1.0 / pi
    y = b_s.astype(float) - a_s.astype(float)
    Nh = float(w.sum())
    yw = float((w * y).sum()) / Nh
    theta = qa1 + yw
    g = (1.0 - pi) / pi ** 2
    vs = float((g * (y - yw) ** 2).sum()) / Nh ** 2
    pool = _pool(theta, N1, qb2, N2)
    est = qb2 - theta
    return est, est / math.sqrt(pool * (1 - pool) * (1 / N1 + 1 / N2) + vs), vs


def testable(a_s, b_s) -> bool:
    return int(a_s.sum()) >= MIN_EVENTS and int(b_s.sum()) >= MIN_EVENTS


# ---------------------------------------------------------------- L1：安慰剂

def one_split(rng, A, DB, DA):
    n = A.shape[0]
    perm = rng.permutation(n)
    w1, w2 = perm[: n // 2], perm[n // 2:]
    A1, DB1, DB2 = A[w1], DB[w1], DB[w2]
    B1, B2 = (DB1 > 0).astype(np.int8), (DB2 > 0).astype(np.int8)
    N1, N2 = len(w1), len(w2)
    qa1, qb2 = A1.mean(0), B2.mean(0)
    u = uncertainty(DA[w1])
    out = {}
    for f in FRACS:
        nb = max(2, int(round(f * N1)))
        pi_band = inclusion_probs(u, nb)
        for design in DESIGNS:
            idx, pi = draw_uniform(rng, N1, nb) if design == "uniform" else draw_band(rng, pi_band)
            zt, zp, nt = np.zeros(A.shape[1]), np.zeros(A.shape[1]), 0
            for j in range(A.shape[1]):
                a_s, b_s, d_s = A1[idx, j], B1[idx, j], DB1[idx, j]
                if not testable(a_s, b_s):
                    continue
                nt += 1
                zt[j] = thr_one(a_s, d_s, pi, qa1[j], DB2[:, j], N1, N2)[1]
                zp[j] = ppi_one(a_s, b_s, pi, qa1[j], qb2[j], N1, N2)[1]
            out[(design, f)] = {"thr": len(t32.bh(t32.pvalues(zt))), "ppi": len(t32.bh(t32.pvalues(zp))),
                                "testable": nt, "size": len(idx)}
    return out


def placebo_pair(A, DB, DA, sizes=SIZES, r=R_SPLITS, seed=SEED_SPLIT) -> dict:
    rng = np.random.default_rng(seed)
    res = {}
    for size in sizes:
        n = A.shape[0] if size is None else size
        if n > A.shape[0]:
            continue
        cells = {(d, f): {"thr": [], "ppi": [], "testable": [], "size": []} for d in DESIGNS for f in FRACS}
        for _ in range(r):
            idx = rng.choice(A.shape[0], n, replace=False)
            o = one_split(rng, A[idx], DB[idx], DA[idx])
            for key, v in o.items():
                for m in ("thr", "ppi", "testable", "size"):
                    cells[key][m].append(v[m])
        res[str(n)] = {d: {str(f): {"thr_share_any": round(float(np.mean(np.array(cells[(d, f)]["thr"]) > 0)), 4),
                                    "ppi_share_any": round(float(np.mean(np.array(cells[(d, f)]["ppi"]) > 0)), 4),
                                    "thr_mean_false": round(float(np.mean(cells[(d, f)]["thr"])), 3),
                                    "ppi_mean_false": round(float(np.mean(cells[(d, f)]["ppi"])), 3),
                                    "mean_testable": round(float(np.mean(cells[(d, f)]["testable"])), 2),
                                    "mean_size": round(float(np.mean(cells[(d, f)]["size"])), 1)}
                           for f in FRACS} for d in DESIGNS}
    big = [k for k in res if int(k) >= 1000]
    focus = {(d, m): float(np.mean([res[k][d][str(f)][f"{m}_share_any"] for k in big for f in FOCUS_FRACS]))
             for d in DESIGNS for m in EST}
    return {"results": res, "focus_cells": len(big) * len(FOCUS_FRACS),
            "focus_mean": {f"{d}_{m}": round(v, 4) for (d, m), v in focus.items()},
            "band_controlled": bool(big) and focus[("band", "thr")] <= OK and focus[("band", "ppi")] <= OK}


# ---------------------------------------------------------------- L2、L3：植入变化

def planted_pair(A, DB, DA, G, r=R_PLANT, seed=SEED_PLANT) -> dict:
    rng = np.random.default_rng(seed)
    n = A.shape[0]
    B = (DB > 0).astype(np.int8)
    qa_all = A.mean(0)
    eligible = [j for j in range(A.shape[1]) if G[:, j].sum() >= t66.MIN_GOLD_SDT and qa_all[j] >= t66.MIN_Q_PLANT]
    keys = [(d, f) for d in DESIGNS for f in FRACS]
    rows, sizes, ess = [], [], []
    for j in eligible:
        g = G[:, j]
        for sign in (1, -1):
            e = {(d, f, m): [] for d, f in keys for m in EST}
            tot = {(d, f): [] for d, f in keys}
            det = {(d, f, m): 0 for d, f in keys for m in EST}
            ntest = {(d, f): 0 for d, f in keys}
            truth = []
            for _ in range(r):
                perm = rng.permutation(n)
                w1, h2 = perm[: n // 2], perm[n // 2:]
                p_h2 = g[h2].mean()
                if sign > 0:
                    wt = np.where(g[h2], 1 + 0.5 / (1 - 1.5 * p_h2), 1.0)
                else:
                    wt = np.where(g[h2], 1 - 0.5 / (1 - 0.5 * p_h2), 1.0)
                w2 = rng.choice(h2, size=len(h2), replace=True, p=wt / wt.sum())
                N1, N2 = len(w1), len(w2)
                a1, b1, d1, d2 = A[w1, j], B[w1, j], DB[w1, j], DB[w2, j]
                qa1, qb1, qb2 = float(a1.mean()), float(b1.mean()), float(B[w2, j].mean())
                truth_a = float(A[w2, j].mean()) - qa1
                truth.append(truth_a)
                ref = {"thr": float((d2 > t66.match_tau(d1, int(a1.sum()))).mean()) - qa1,   # 全读参照
                       "ppi": qb2 - qb1}
                u = uncertainty(DA[w1])
                for f in FRACS:
                    nb = max(2, int(round(f * N1)))
                    pi_band = inclusion_probs(u, nb)
                    for d in DESIGNS:
                        idx, pi = draw_uniform(rng, N1, nb) if d == "uniform" else draw_band(rng, pi_band)
                        a_s, b_s, d_s = a1[idx], b1[idx], d1[idx]
                        et, zt, _ = thr_one(a_s, d_s, pi, qa1, d2, N1, N2)
                        ep, zp, _ = ppi_one(a_s, b_s, pi, qa1, qb2, N1, N2)
                        e[(d, f, "thr")].append(et - ref["thr"])
                        e[(d, f, "ppi")].append(ep - ref["ppi"])
                        tot[(d, f)].append(et - truth_a)
                        if testable(a_s, b_s):
                            ntest[(d, f)] += 1
                            det[(d, f, "thr")] += int(abs(zt) > Z95)
                            det[(d, f, "ppi")] += int(abs(zp) > Z95)
                        if d == "band" and f == 0.1 and sign > 0:
                            ww = 1.0 / pi
                            sizes.append(len(idx))
                            ess.append(float(ww.sum() ** 2 / (ww ** 2).sum()))
            R = {f"{d}_{f}_{m}": float(math.sqrt(np.mean(np.square(e[(d, f, m)])))) for d, f in keys for m in EST}
            denom = float(np.mean(np.abs(truth)))
            rows.append({"label": LABELS[j], "direction": "up" if sign > 0 else "down", "mean_truth": float(np.mean(truth)),
                         "R_bridge": R,
                         "rel_rmse_total_thr": {f"{d}_{f}": (float(math.sqrt(np.mean(np.square(tot[(d, f)])))) / denom
                                                             if denom > 0 else None) for d, f in keys},
                         "detect_rate": {f"{d}_{f}_{m}": det[(d, f, m)] / r for d, f in keys for m in EST},
                         "testable_share": {f"{d}_{f}": ntest[(d, f)] / r for d, f in keys}})

    def ratio_med(num, den, m):
        v = [x["R_bridge"][f"{num}_{m}"] / x["R_bridge"][f"{den}_{m}"] for x in rows if x["R_bridge"][f"{den}_{m}"] > 0]
        return float(np.median(v)) if v else None

    return {"labels": len(eligible), "cells": len(rows),
            "rho_L2": {m: ratio_med("band_0.1", "uniform_0.1", m) for m in EST},
            "rho_L3": {m: ratio_med("band_0.1", "uniform_0.3", m) for m in EST},
            "rho_equal_budget": {f"{f}_{m}": ratio_med(f"band_{f}", f"uniform_{f}", m) for f in FRACS for m in EST},
            "median_detect": {k: float(np.median([x["detect_rate"][k] for x in rows])) for k in rows[0]["detect_rate"]} if rows else None,
            "median_rel_rmse_total_thr": ({k: float(np.median([x["rel_rmse_total_thr"][k] for x in rows
                                                               if x["rel_rmse_total_thr"][k] is not None]))
                                           for k in rows[0]["rel_rmse_total_thr"]} if rows else None),
            "band_size_0.1": {"mean": float(np.mean(sizes)), "min": int(np.min(sizes)), "max": int(np.max(sizes))} if sizes else None,
            "band_ess_0.1": float(np.mean(ess)) if ess else None,
            "rows": rows}


def concentration(A, DB, DA) -> dict:
    """两把尺子不一致的（评论，类别）里，落在 u 最高 20% 评论里的比例（不对齐、按全样本对齐门槛两种）。"""
    u = uncertainty(DA)
    top = u >= np.quantile(u, 0.8)
    raw = (A != (DB > 0))
    aligned = np.zeros_like(raw)
    for j in range(A.shape[1]):
        aligned[:, j] = A[:, j] != (DB[:, j] > t66.match_tau(DB[:, j], int(A[:, j].sum())))
    return {"raw": float(raw[top].sum() / max(raw.sum(), 1)), "aligned": float(aligned[top].sum() / max(aligned.sum(), 1)),
            "top_share_of_comments": float(top.mean())}


# ---------------------------------------------------------------- 汇总与判定

def analyze(rows: list, runs: dict, sizes=SIZES, r_splits=R_SPLITS, r_plant=R_PLANT) -> dict:
    G, _ = t66.gold_arrays(rows)
    deg = {k: t66.degenerate(v) for k, v in runs.items() if v is not None}
    usable = {k for k, v in runs.items() if v is not None and not deg[k]}
    out = {"n_sample": len(rows), "degenerate": {k: v for k, v in deg.items() if v}, "switches": {}}
    for sid, kind, a, b in SWITCHES:
        if a not in usable or b not in usable:
            out["switches"][sid] = {"status": "not testable"}
            continue
        DA, DB = runs[a], runs[b]
        A = (DA > 0).astype(np.int8)
        out["switches"][sid] = {"kind": kind, "A": a, "B": b,
                                "L1": placebo_pair(A, DB, DA, sizes=sizes, r=r_splits),
                                "L2": planted_pair(A, DB, DA, G, r=r_plant),
                                "concentration": concentration(A, DB, DA)}
    sw = {k: v for k, v in out["switches"].items() if "L1" in v}
    l1 = {k: v["L1"]["band_controlled"] for k, v in sw.items()}
    l2_ok = {k: v for k, v in sw.items() if v["L2"]["cells"] > 0 and v["L2"]["rho_L2"]["thr"] is not None}
    rho2 = {k: v["L2"]["rho_L2"]["thr"] for k, v in l2_ok.items()}
    rho3 = {k: v["L2"]["rho_L3"]["thr"] for k, v in l2_ok.items() if v["L2"]["rho_L3"]["thr"] is not None}
    n2 = len(rho2)
    out["verdicts"] = {
        "L1": {"testable": len(l1), "controlled": sum(l1.values()), "holds": bool(l1) and all(l1.values())},
        "L2": {"testable": n2, "rho_below_1": sum(v < 1 for v in rho2.values()),
               "median_rho": float(np.median(list(rho2.values()))) if rho2 else None,
               "holds": bool(n2) and sum(v < 1 for v in rho2.values()) >= 0.8 * n2 and float(np.median(list(rho2.values()))) <= 0.8},
        "L3": {"testable": len(rho3), "ratio_at_most_1": sum(v <= 1 for v in rho3.values()),
               "holds": bool(rho3) and sum(v <= 1 for v in rho3.values()) >= 0.8 * len(rho3)}}
    return out


def jsonable(o):
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def fmt(x, nd=3):
    return "—" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def write_md(o: dict, path: str) -> None:
    v = o["verdicts"]
    L = ["# T67 · 结果（按 artifacts/t67_band_bridge_plan.md 执行）", "",
         f"生成时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}；样本 {o['n_sample']} 条。", "",
         "## 判定", "", "| 项 | 结果 | 判定 |", "|---|---|---|",
         f"| L1 有效（主要） | band 的 thr、ppi 在 8 个关心格子上都受控：{v['L1']['controlled']}/{v['L1']['testable']} | {'成立' if v['L1']['holds'] else '不成立'} |",
         f"| L2 同预算更准（主要） | thr 上 ρ < 1 的换法 {v['L2']['rho_below_1']}/{v['L2']['testable']}，ρ 中位数 {fmt(v['L2']['median_rho'])} | {'成立' if v['L2']['holds'] else '不成立'} |",
         f"| L3 三分之一预算（次要） | thr 上比值 ≤ 1 的换法 {v['L3']['ratio_at_most_1']}/{v['L3']['testable']} | {'成立' if v['L3']['holds'] else '不成立'} |", ""]
    if o["degenerate"]:
        L += ["退化的运行（不进检验）：" + "；".join(f"{k}：{', '.join(x)}" for k, x in o["degenerate"].items()), ""]
    L += ["## L1 安慰剂：8 个关心格子上「报出至少一处变化」的平均比例（阈值 0.0808）", "",
          "| 换法 | 均匀 thr | band thr | 均匀 ppi | band ppi | 受控 |", "|---|---|---|---|---|---|"]
    for sid, s in o["switches"].items():
        if "L1" not in s:
            L.append(f"| {sid} | 不可检验 | | | | |")
            continue
        fm = s["L1"]["focus_mean"]
        L.append(f"| {sid} | {fm['uniform_thr']} | {fm['band_thr']} | {fm['uniform_ppi']} | {fm['band_ppi']} | {s['L1']['band_controlled']} |")
    L += ["", "## L2、L3 植入变化：桥接误差的 RMSE 之比（各类别和方向的中位数）", "",
          "| 换法 | 类别×方向 | thr：band/均匀（10%） | thr：band 10%/均匀 30% | ppi：band/均匀（10%） | ppi：band 10%/均匀 30% | thr 同预算 5% / 30% |",
          "|---|---|---|---|---|---|---|"]
    for sid, s in o["switches"].items():
        if "L2" not in s:
            continue
        p = s["L2"]
        L.append(f"| {sid} | {p['cells']} | {fmt(p['rho_L2']['thr'])} | {fmt(p['rho_L3']['thr'])} | {fmt(p['rho_L2']['ppi'])} | "
                 f"{fmt(p['rho_L3']['ppi'])} | {fmt(p['rho_equal_budget']['0.05_thr'])} / {fmt(p['rho_equal_budget']['0.3_thr'])} |")
    L += ["", "## 只描述", "",
          "| 换法 | 检出率中位数 thr（均匀 10% / band 10% / 均匀 30%） | 检出率中位数 ppi（同上） | band 10% 的实际条数（均值，范围） | 有效样本量 | 不一致落在 u 最高 20% 的比例（不对齐 / 对齐后） |",
          "|---|---|---|---|---|---|"]
    for sid, s in o["switches"].items():
        if "L2" not in s:
            continue
        p, c = s["L2"], s["concentration"]
        md = p["median_detect"] or {}
        bs = p["band_size_0.1"] or {}
        L.append(f"| {sid} | {fmt(md.get('uniform_0.1_thr'), 2)} / {fmt(md.get('band_0.1_thr'), 2)} / {fmt(md.get('uniform_0.3_thr'), 2)} | "
                 f"{fmt(md.get('uniform_0.1_ppi'), 2)} / {fmt(md.get('band_0.1_ppi'), 2)} / {fmt(md.get('uniform_0.3_ppi'), 2)} | "
                 f"{fmt(bs.get('mean'), 1)}（{bs.get('min')}–{bs.get('max')}） | {fmt(p['band_ess_0.1'], 1)} | {fmt(c['raw'])} / {fmt(c['aligned'])} |")
    L += ["", "Q1 用的是 int8 运行：T66 登记的缓存核对里，缓存与逐条算最多差 7.23，224 个标签里翻了 2 个。"]
    io.open(path, "w", encoding="utf-8", newline="\n").write("\n".join(L) + "\n")


# ---------------------------------------------------------------- 自检

def synth(N=4000, k=6, seed=7, shift=0.4, noise=0.6):
    """合成数据：A 的分数 d_A；B 的分数 = d_A + 噪声 − 门槛偏移。不一致集中在门槛附近。"""
    rng = np.random.default_rng(seed)
    mu = rng.uniform(-3.0, -1.0, k)
    DA = rng.normal(0, 1.2, (N, k)) + mu
    DB = DA + rng.normal(0, noise, (N, k)) - shift
    return DA, DB


def self_test() -> int:
    ok = True

    def check(cond, msg):
        nonlocal ok
        print(("通过 " if cond else "失败 ") + msg)
        ok = ok and bool(cond)

    rng = np.random.default_rng(1)
    # 1) 入样概率
    u = rng.gamma(2.0, 1.0, 3000)
    for n in (150, 300, 900):
        pi = inclusion_probs(u, n)
        o = np.argsort(u)
        check(abs(pi.sum() - n) < 1e-6 and pi.min() > 0 and pi.max() <= 1 and np.all(np.diff(pi[o]) >= -1e-12),
              f"入样概率：和为 {n}、在 (0, 1] 内、随 u 单调")
    pi = inclusion_probs(np.ones(1000), 100)
    check(np.allclose(pi, 0.1), "u 全相等时 π 都等于 n/N")
    # 2) 权重相等时与 T66 逐位相同
    same = True
    for t in range(300):
        m = int(rng.integers(20, 200))
        sc = np.round(rng.normal(0, 1, m), int(rng.integers(0, 3)))     # 有时带并列的分数
        a = (rng.random(m) < rng.uniform(0, 1)).astype(np.int8)
        if t % 50 == 0:
            a[:] = 0
        if t % 50 == 1:
            a[:] = 1
        same &= match_tau_w(sc, a, np.full(m, 3.7)) == t66.match_tau(sc, int(a.sum()))
    check(same, "match_tau_w 权重相等时与 t66.match_tau 相同（含并列、k = 0、k = |S|）")
    DA, DB = synth(N=2000, k=5, seed=3)
    A = (DA > 0).astype(np.int8)
    A1, DB1, DB2 = A[:1000], DB[:1000], DB[1000:]
    idx = np.sort(rng.choice(1000, 300, replace=False))
    zt66, est66 = t66.thr_z(A1, DB1, DB2, idx, 0.3)
    pi = np.full(300, 0.3)
    mine = [thr_one(A1[idx, j], DB1[idx, j], pi, A1[:, j].mean(), DB2[:, j], 1000, 1000) for j in range(5)]
    check(np.allclose([x[1] for x in mine], zt66, rtol=1e-12, atol=1e-12) and np.allclose([x[0] for x in mine], est66),
          "均匀抽样时 thr 的估计和 z 与 t66.thr_z 逐位相同")
    B1 = (DB1 > 0).astype(np.int8)
    th = [A1[:, j].mean() + (B1[idx, j].mean() - A1[idx, j].mean()) for j in range(5)]
    mine = [(DB2[:, j] > 0).mean() - ppi_one(A1[idx, j], B1[idx, j], pi, A1[:, j].mean(), (DB2[:, j] > 0).mean(), 1000, 1000)[0]
            for j in range(5)]
    check(np.allclose(th, mine), "均匀抽样时 ppi 的点估计等于 t32 bridge_ppi 的 θ")
    # 3) 合成数据：band 无偏、方差公式对得上、比均匀更准
    DA, DB = synth(N=4000, k=6, seed=11)
    A = (DA > 0).astype(np.int8)
    B = (DB > 0).astype(np.int8)
    N1 = 4000
    d2 = DB + np.random.default_rng(5).normal(0, 0.0, DB.shape)       # 窗 2 用同一批（只看桥接误差）
    u = uncertainty(DA)
    nb = 400
    pib = inclusion_probs(u, nb)
    r2 = np.random.default_rng(9)
    errs = {(d, m): [] for d in DESIGNS for m in EST}
    vss = {(d, m): [] for d in DESIGNS for m in EST}
    for _ in range(600):
        for d in DESIGNS:
            idx, pi = draw_uniform(r2, N1, nb) if d == "uniform" else draw_band(r2, pib)
            for j in range(6):
                qa1, qb1, qb2 = A[:, j].mean(), B[:, j].mean(), B[:, j].mean()
                ref_t = (d2[:, j] > t66.match_tau(DB[:, j], int(A[:, j].sum()))).mean() - qa1
                et, _, vt = thr_one(A[idx, j], DB[idx, j], pi, qa1, d2[:, j], N1, N1)
                ep, _, vp = ppi_one(A[idx, j], B[idx, j], pi, qa1, qb2, N1, N1)
                errs[(d, "thr")].append((j, et - ref_t))
                errs[(d, "ppi")].append((j, ep - (qb2 - qb1)))
                vss[(d, "thr")].append((j, vt))
                vss[(d, "ppi")].append((j, vp))
    for m in EST:
        e = np.array([[x for jj, x in errs[("band", m)] if jj == j] for j in range(6)])
        v = np.array([[x for jj, x in vss[("band", m)] if jj == j] for j in range(6)])
        bias_ok = np.all(np.abs(e.mean(1)) < 3.5 * e.std(1) / math.sqrt(e.shape[1]) + 1e-4)
        vr = v.mean(1) / np.maximum(e.var(1), 1e-12)
        check(bias_ok, f"合成数据：band 的 {m} 没有可见的偏差")
        check(np.all((vr > 0.6) & (vr < 1.8)), f"合成数据：band 的 {m} 方差公式与实际方差之比在 0.6–1.8 之间（{np.round(vr, 2).tolist()}）")
        eu = np.array([[x for jj, x in errs[("uniform", m)] if jj == j] for j in range(6)])
        ratio = np.sqrt((e ** 2).mean(1) / np.maximum((eu ** 2).mean(1), 1e-12))
        check(np.median(ratio) < 1, f"合成数据：band 的 {m} 桥接误差小于均匀（RMSE 比中位数 {np.median(ratio):.2f}）")
    # 4) 合成数据上的安慰剂：误报受控
    DA, DB = synth(N=2000, k=28, seed=21)
    A = (DA > 0).astype(np.int8)
    rp = placebo_pair(A, DB, DA, sizes=(2000,), r=60, seed=4)
    fm = rp["focus_mean"]
    check(all(fm[k] <= 0.15 for k in fm), f"合成数据上的安慰剂：各设计误报比例不高（{fm}）")
    # 5) 植入变化跑得通、可复现
    G = np.zeros_like(A, bool)
    G[:, :4] = DA[:, :4] > np.quantile(DA[:, :4], 0.9, axis=0)
    p1 = planted_pair(A, DB, DA, G, r=8, seed=2)
    p2 = planted_pair(A, DB, DA, G, r=8, seed=2)
    check(p1["cells"] > 0 and json.dumps(jsonable(p1), sort_keys=True) == json.dumps(jsonable(p2), sort_keys=True),
          f"植入变化：跑得通（{p1['cells']} 格）、同一种子结果相同")
    print("自检", "全部通过" if ok else "有失败")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--final", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.final:
        print("真跑要加 --final（计划规定只分析一次）")
        return 2
    rows = t66.load_sample()
    ids = [r["record_id"] for r in rows]
    names = sorted({lab for s in SWITCHES for lab in s[2:]})
    runs = {k: t66.load_run(k, ids) for k in names}
    o = analyze(rows, runs)
    os.makedirs(paths.ARTIFACTS, exist_ok=True)
    json.dump(jsonable(o), io.open(os.path.join(paths.ARTIFACTS, "t67_band_bridge.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, "t67_band_bridge.md"))
    v = o["verdicts"]
    print(f"已写出 artifacts/t67_band_bridge.{{md,json}}：L1 {v['L1']['holds']}，L2 {v['L2']['holds']}，L3 {v['L3']['holds']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
