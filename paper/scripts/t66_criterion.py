# -*- coding: utf-8 -*-
"""T66 · 换尺子挪的是判定门槛：K1 推广、K2 机制、K3 门槛对齐、K4 投票缓冲

按 artifacts/t66_criterion_plan.md 第三、四节执行，只分析一次，真跑必须加 --final。
数据：data/goemotions/t66/t66_pool.jsonl 的前 10,000 条（评论和各位标注员的标签）；
运行：data/goemotions/t66/runs/<运行>.npz（ids、d：10,000 × 28 的 true 与 false 的 logit 之差）和 <运行>.json。
标签 = d > 0。一条评论某次运行里 d 有 NaN，就算这次运行在这条上失败（每条最多两次机会已在 Kaggle 上用完）。

  - K1（主要，U1a 的规则和函数）：每个换法 t46.full_paired（任一边 ≥ 10 次，McNemar 精确，BH 0.05）；
    参照 = 三对重跑里显著比例最大的；超过噪声 = 显著 > 0、比例高于参照、单侧 Fisher p < 0.05（t42.fisher_greater）
  - K2（主要）：x02 第 1 项的 SDT 分解（至少有一个金标准正例的评论；金标准正例 ≥ 30 的类别）；
    平均 |Δq| ≥ 0.5 个百分点的换法才判；share_c、share_d
  - K3（主要）：门槛对齐 bridge_thr。K3a 安慰剂（t34.analyze 同一套分割，t32.method_z 同一个桥接样本）；
    K3b 植入变化（金标准加权重抽，相对 RMSE，对比按比例换算）
  - K4（次要）：两个三模型投票组，换一个组员时投票组的平均 |变化| ÷ 单个模型的
  - 只描述：各运行对金标准的宏平均 F1、标签数、neutral 比例；各换法逐类 Δq、Δc、Δd′、AUC、命中率与虚报率同向的类别数、
    翻转按评分者比例分档；K3 全部格子、naive 与 bridge_reg 照 T59 A2 的规则、植入变化的检出率、逐条的好处、理论预测对照

用法（在 paper/ 下，用装了 numpy、scipy、能导入后端的 Python）：
  python scripts/t66_criterion.py --self-test        合成数据，不碰真结果
  python scripts/t66_criterion.py --final
输出：artifacts/t66_criterion.{md,json}
"""
from __future__ import annotations

import argparse
import collections
import copy
import datetime
import importlib.util
import io
import json
import math
import os
import sys

import numpy as np
from scipy.stats import binomtest, norm, rankdata

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
W = paths.PAPER
T66 = os.path.join(W, "data", "goemotions", "t66")
POOL = os.path.join(T66, "t66_pool.jsonl")
RUNS_DIR = os.path.join(T66, "runs")
N_SAMPLE = 10_000
LABELS = ("admiration", "amusement", "anger", "annoyance", "approval", "caring", "confusion", "curiosity", "desire",
          "disappointment", "disapproval", "disgust", "embarrassment", "excitement", "fear", "gratitude", "grief", "joy",
          "love", "nervousness", "optimism", "pride", "realization", "relief", "remorse", "sadness", "surprise", "neutral")
K = len(LABELS)
SWITCHES = [("U1", "upgrade", "ge66_qwen2_15b_r1", "ge66_qwen25_15b_r1"),
            ("U2", "upgrade", "ge66_qwen25_3b_r1", "ge66_qwen3_4b_r1"),
            ("U3", "upgrade", "ge66_phi3_mini_r1", "ge66_phi35_mini_r1"),
            ("U4", "upgrade", "ge66_phi35_mini_r1", "ge66_phi4_mini_r1"),
            ("U5", "upgrade", "ge66_granite31_2b_r1", "ge66_granite33_2b_r1"),
            ("U6", "upgrade", "ge66_smollm2_17b_r1", "ge66_smollm3_3b_r1"),
            ("Q1", "quantization", "ge66_qwen25_3b_r1", "ge66_qwen25_3b_int8_r1"),
            ("Q2", "quantization", "ge66_qwen25_3b_r1", "ge66_qwen25_3b_nf4_r1"),
            ("Q3", "quantization", "ge66_phi35_mini_r1", "ge66_phi35_mini_nf4_r1"),
            ("P1", "paraphrase", "ge66_qwen25_3b_r1", "ge66_qwen25_3b_para_r1"),
            ("P2", "paraphrase", "ge66_phi35_mini_r1", "ge66_phi35_mini_para_r1")]
RERUNS = [("R1", "ge66_qwen3_4b_r1", "ge66_qwen3_4b_r2"), ("R2", "ge66_phi4_mini_r1", "ge66_phi4_mini_r2"),
          ("R3", "ge66_qwen25_3b_nf4_r1", "ge66_qwen25_3b_nf4_r2")]
PANELS = {"panel1": (("ge66_qwen25_3b_r1", "ge66_phi35_mini_r1", "ge66_granite31_2b_r1"), ("U2", "U4", "U5")),
          "panel2": (("ge66_qwen2_15b_r1", "ge66_phi3_mini_r1", "ge66_smollm2_17b_r1"), ("U1", "U3", "U6"))}
SIZES, R_SPLITS, SEED_SPLIT, FRACS = (400, 1000, 2000, 5000, None), 200, 20261123, (0.1, 0.3, 0.5)
R_PLANT, SEED_PLANT, FRAC_PLANT, MIN_Q_PLANT = 100, 20261124, 0.3, 0.01
MIN_GOLD_SDT, MIN_DQ_K2, MIN_GOLD_F1, MIN_EVENTS = 30, 0.005, 10, 10
OK = 0.05 + 2 * (0.05 * 0.95 / R_SPLITS) ** 0.5                     # 0.0808，同 T33


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(W, "scripts", file))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


t46 = _load("t46", "t46_t5_pairs.py")      # full_paired：U1a 的口径；也带进 t42
t34 = _load("t34", "t34_pool_placebo.py")  # analyze、verdicts：T33、T59 A2 同一实现
t32, t42 = t34.t32, t46.t42


# ---------------------------------------------------------------- 读数据

def load_sample(path: str = POOL, n: int = N_SAMPLE) -> list:
    rows = []
    for line in io.open(path, encoding="utf-8"):
        if line.strip():
            rows.append(json.loads(line))
            if len(rows) == n:
                break
    return rows


def gold_arrays(rows: list) -> tuple:
    """G[i, l] = 至少 2 位有效标注员选了 l；Rs[i, l] = 选 l 的有效标注员比例。"""
    G = np.zeros((len(rows), K), bool)
    Rs = np.zeros((len(rows), K))
    col = {lab: j for j, lab in enumerate(LABELS)}
    for i, r in enumerate(rows):
        c = collections.Counter(lab for rt in r["ratings"] for lab in set(rt["labels"]))
        for lab, v in c.items():
            G[i, col[lab]] = v >= 2
            Rs[i, col[lab]] = v / len(r["ratings"])
    return G, Rs


def load_run(label: str, ids: list):
    """→ d（按样本顺序，n × 28 float64）或 None（运行不存在）。"""
    path = os.path.join(RUNS_DIR, label + ".npz")
    if not os.path.exists(path):
        return None
    z = np.load(path, allow_pickle=False)
    rid = [str(x) for x in z["ids"]]
    if rid != list(ids):
        raise SystemExit(f"{label}: ids differ from the sample order")
    return z["d"].astype(np.float64)


def degenerate(d) -> list:
    """计划第二节的退化规则；返回命中的理由（空 = 不退化）。"""
    why = []
    if np.isnan(d).all():
        return ["all NaN"]
    ok = ~np.isnan(d).any(1)
    y = d[ok] > 0
    lpc = float(y.sum(1).mean())
    if lpc > 8 or lpc < 0.3:
        why.append(f"labels per comment {lpc:.2f}")
    if int((y.sum(0) >= 10).sum()) < 10:
        why.append(f"labels used >= 10 times: {int((y.sum(0) >= 10).sum())}")
    if np.isnan(d).any():
        why.append(f"NaN rows {int((~ok).sum())}")
    return why


# ---------------------------------------------------------------- K1

def sets_of(d, idx) -> dict:
    return {i: {LABELS[j] for j in np.flatnonzero(d[i] > 0)} for i in idx}


def k1_pair(da, db) -> dict:
    ok = np.flatnonzero(~np.isnan(da).any(1) & ~np.isnan(db).any(1))
    res = t46.full_paired(sets_of(da, ok), sets_of(db, ok), list(ok))
    res["share"] = res["significant"] / max(res["tested"], 1)
    return res


# ---------------------------------------------------------------- K2：x02 第 1 项

def sdt(y, g):
    """y：标签（bool 向量），g：金标准。对数线性校正的 H、F，d′、c，出现率 q。"""
    pos, neg = g.sum(), (~g).sum()
    h = (np.sum(y & g) + 0.5) / (pos + 1)
    f = (np.sum(y & ~g) + 0.5) / (neg + 1)
    zh, zf = norm.ppf(h), norm.ppf(f)
    return {"p": pos / len(g), "H": h, "F": f, "d": zh - zf, "c": -(zh + zf) / 2, "q": float(y.mean())}


def q_of(p, d, c):
    return p * norm.cdf(d / 2 - c) + (1 - p) * norm.cdf(-d / 2 - c)


def auc(score, g):
    n1, n0 = int(g.sum()), int((~g).sum())
    if n1 == 0 or n0 == 0:
        return None
    r = rankdata(score)
    return float((r[g].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def k2_pair(da, db, G) -> dict:
    ok = ~np.isnan(da).any(1) & ~np.isnan(db).any(1) & G.any(1)
    gi = G[ok]
    keep = [j for j in range(K) if gi[:, j].sum() >= MIN_GOLD_SDT]
    rows = []
    for j in keep:
        g = gi[:, j]
        A, B = sdt(da[ok, j] > 0, g), sdt(db[ok, j] > 0, g)
        rows.append({"label": LABELS[j], "dq": B["q"] - A["q"],
                     "dq_c": q_of(A["p"], A["d"], B["c"]) - q_of(A["p"], A["d"], A["c"]),
                     "dq_d": q_of(A["p"], B["d"], A["c"]) - q_of(A["p"], A["d"], A["c"]),
                     "dc": B["c"] - A["c"], "dd": B["d"] - A["d"], "dH": B["H"] - A["H"], "dF": B["F"] - A["F"],
                     "auc_a": auc(da[ok, j], g), "auc_b": auc(db[ok, j], g)})
    dq = np.array([r["dq"] for r in rows])
    ss = float(np.sum(dq ** 2))

    def share(key):
        return 1 - float(np.sum((dq - np.array([r[key] for r in rows])) ** 2)) / ss if ss > 0 else float("nan")
    same = [(r["dH"] > 0) == (r["dF"] > 0) for r in rows if abs(r["dH"]) > 1e-12 and abs(r["dF"]) > 1e-12]
    dauc = [abs(r["auc_b"] - r["auc_a"]) for r in rows if r["auc_a"] is not None and r["auc_b"] is not None]
    return {"n_docs": int(ok.sum()), "labels": len(rows), "mean_abs_dq": float(np.mean(np.abs(dq))) if rows else 0.0,
            "share_c": share("dq_c"), "share_d": share("dq_d"),
            "co_move": sum(same), "co_move_of": len(same),
            "co_move_sign_p": float(binomtest(sum(same), len(same), 0.5, alternative="greater").pvalue) if same else None,
            "median_abs_dc": float(np.median([abs(r["dc"]) for r in rows])) if rows else None,
            "median_abs_dd": float(np.median([abs(r["dd"]) for r in rows])) if rows else None,
            "median_abs_dauc": float(np.median(dauc)) if dauc else None,
            "mean_dc": float(np.mean([r["dc"] for r in rows])) if rows else None,
            "sd_dc": float(np.std([r["dc"] for r in rows], ddof=1)) if len(rows) > 1 else None,
            "rows": [{k: (round(v, 5) if isinstance(v, float) else v) for k, v in r.items()} for r in rows]}


# ---------------------------------------------------------------- K3：门槛对齐

def match_tau(scores: np.ndarray, k: int) -> float:
    """S 上 B 的门槛：使 [score > τ] 的条数等于 k（A 在 S 上的正例数）。"""
    n = len(scores)
    if k <= 0:
        return float(np.max(scores)) + 1.0
    if k >= n:
        return float(np.min(scores)) - 1.0
    s = np.sort(scores)[::-1]
    return float((s[k - 1] + s[k]) / 2)


def thr_z(A1, DB1, DB2, idx, frac):
    """门槛对齐的 z（新窗减旧窗，落在 A 的刻度上）与估计值；方差见计划第三节 K3。"""
    N1, N2, n = A1.shape[0], DB2.shape[0], len(idx)
    a_s, d_s = A1[idx], DB1[idx]
    z, est = np.zeros(A1.shape[1]), np.zeros(A1.shape[1])
    for j in range(A1.shape[1]):
        tau = match_tau(d_s[:, j], int(a_s[:, j].sum()))
        q1, q2 = A1[:, j].mean(), (DB2[:, j] > tau).mean()
        r = (int(((d_s[:, j] > tau) != (a_s[:, j] == 1)).sum()) + 1) / (n + 2)
        pool = np.clip((q1 * N1 + q2 * N2) / (N1 + N2), 0.5 / (N1 + N2), 1 - 0.5 / (N1 + N2))
        v = pool * (1 - pool) * (1 / N1 + 1 / N2) + (1 - frac) * r / n
        est[j] = q2 - q1
        z[j] = est[j] / math.sqrt(v)
    return z, est


def one_split(rng, A, B, DB):
    """t34.one_split 的同一套随机数，另加 bridge_thr（与 t32.method_z 用同一个桥接样本）。"""
    n = A.shape[0]
    perm = rng.permutation(n)
    w1, w2 = perm[: n // 2], perm[n // 2:]
    A1, B1, B2 = A[w1], B[w1], B[w2]
    out = {}
    for f in FRACS:
        N1 = A1.shape[0]
        nb = max(2, int(round(f * N1)))
        idx = copy.deepcopy(rng).choice(N1, nb, replace=False)        # method_z 里第一次抽的就是这些行
        Y1, Y2 = np.zeros_like(A1), np.zeros_like(B2)
        z, _ = t32.method_z(rng, A1, B1, B2, Y1, Y2, f, m_gold=2)
        zt, _ = thr_z(A1, DB[w1], DB[w2], idx, f)
        a_s, b_s = A1[idx], B1[idx]
        testable = (a_s.sum(0) >= t32.MIN_BRIDGE_EVENTS) & (b_s.sum(0) >= t32.MIN_BRIDGE_EVENTS)
        cb_s, c_b2 = b_s.sum(0), B2.sum(0)
        exact = np.array([0.0 if t else t32.z_from_p(t32.fisher_two_sided(int(cb_s[j]), nb, int(c_b2[j]), B2.shape[0]),
                                                     c_b2[j] / B2.shape[0] - cb_s[j] / nb) for j, t in enumerate(testable)])
        zt = np.where(testable, zt, exact)
        out[f] = {m: len(t32.bh(t32.pvalues(z[m]))) for m in t34.METHODS}
        out[f]["bridge_thr"] = len(t32.bh(t32.pvalues(zt)))
        out[f]["_testable"] = z["_testable_share"]
    return out


def k3a_pair(A, B, DB, sizes=SIZES, r=R_SPLITS, seed=SEED_SPLIT) -> dict:
    """t34.analyze 的同一套循环和随机数（所以 naive、bridge_reg 等与 t34.analyze 逐位相同），另加 bridge_thr。"""
    t32.K = A.shape[1]
    rng = np.random.default_rng(seed)
    methods = tuple(t34.METHODS) + ("bridge_thr",)
    res = {}
    for size in sizes:
        n = A.shape[0] if size is None else size
        if n > A.shape[0]:
            continue
        cells = {f: {m: [] for m in methods} | {"_testable": []} for f in FRACS}
        for _ in range(r):
            idx = rng.choice(A.shape[0], n, replace=False)
            o = one_split(rng, A[idx], B[idx], DB[idx])
            for f in FRACS:
                for m in methods:
                    cells[f][m].append(o[f][m])
                cells[f]["_testable"].append(o[f]["_testable"])
        res[str(n)] = {str(f): {"testable_share": round(float(np.mean(c["_testable"])), 3),
                                **{m: {"share_splits_any": round(float(np.mean(np.array(c[m]) > 0)), 4),
                                       "mean_false_changes": round(float(np.mean(c[m])), 3)} for m in methods}}
                       for f, c in cells.items()}
    big = [k for k in res if int(k) >= 1000]
    focus = [res[k][f]["bridge_thr"]["share_splits_any"] for k in big for f in ("0.3", "0.5")]
    return {"results": res, "t34_verdicts": t34.verdicts(res, r=r), "focus_cells": len(focus),
            "bridge_thr_focus_mean": round(float(np.mean(focus)), 4) if focus else None,
            "controlled": bool(focus) and float(np.mean(focus)) <= OK}


def reg_z(A1, B1, B2, s_pos, frac):
    """t32.method_z 里 bridge_reg 的同一公式（新尺子刻度上的变化），给一个类别算 z。"""
    N1, N2, n = A1.shape[0], B2.shape[0], len(s_pos)
    theta, rho2 = t32.regression_estimate(A1, A1[s_pos], B1[s_pos])
    c_b2 = B2.sum(0)
    pool = np.clip((theta * N1 + c_b2) / (N1 + N2), 0.5 / (N1 + N2), 1 - 0.5 / (N1 + N2))
    s2 = pool * (1 - pool)
    return t32.wald(c_b2 / N2 - theta, s2 * ((1 - rho2) / n + rho2 / N1) + s2 / N2)


def k3b_pair(A, DB, G, r=R_PLANT, seed=SEED_PLANT) -> dict:
    """植入变化：金标准含 l* 的评论在窗 2 里按权重多抽（或少抽），真值用 A 自己的读数。"""
    rng = np.random.default_rng(seed)
    n = A.shape[0]
    B = (DB > 0).astype(np.int8)
    qa_all = A.mean(0)
    eligible = [j for j in range(A.shape[1]) if G[:, j].sum() >= MIN_GOLD_SDT and qa_all[j] >= MIN_Q_PLANT]
    rows = []
    for j in eligible:
        g = G[:, j]
        HA, FA = A[g, j].mean(), A[~g, j].mean()
        HB, FB = B[g, j].mean(), B[~g, j].mean()
        JA, JB = HA - FA, HB - FB
        tau_star = match_tau(DB[:, j], int(A[:, j].sum()))          # 全样本对齐的门槛：理论预测用
        Bs = DB[:, j] > tau_star
        JBs = Bs[g].mean() - Bs[~g].mean()
        for sign in (1, -1):
            est = {"thr": [], "ratio": [], "naive": []}
            pred = {"thr": [], "ratio": []}
            truth, missing, detect = [], 0, {"thr": 0, "reg": 0}
            for _ in range(r):
                perm = rng.permutation(n)
                w1, h2 = perm[: n // 2], perm[n // 2:]
                p_h2 = g[h2].mean()
                if sign > 0:
                    w = np.where(g[h2], 1 + 0.5 / (1 - 1.5 * p_h2), 1.0)
                else:
                    w = np.where(g[h2], 1 - 0.5 / (1 - 0.5 * p_h2), 1.0)
                w2 = rng.choice(h2, size=len(h2), replace=True, p=w / w.sum())
                s_pos = rng.choice(len(w1), size=int(round(FRAC_PLANT * len(w1))), replace=False)
                s = w1[s_pos]
                qa1, qa2 = A[w1, j].mean(), A[w2, j].mean()
                truth.append(qa2 - qa1)
                tau = match_tau(DB[s, j], int(A[s, j].sum()))
                est["thr"].append((DB[w2, j] > tau).mean() - qa1)
                qbs = B[s, j].mean()
                if qbs > 0:
                    est["ratio"].append(A[s, j].mean() / qbs * B[w2, j].mean() - qa1)
                else:
                    est["ratio"].append(np.nan)
                    missing += 1
                est["naive"].append(B[w2, j].mean() - qa1)
                p1, p2 = g[w1].mean(), g[w2].mean()
                pred["ratio"].append((p2 - p1) * (FA * JB - FB * JA) / max(FB + p1 * JB, 1e-9))
                pred["thr"].append((p2 - p1) * (JBs - JA))
                # 检出率（只描述）：门槛对齐、回归桥接各自的双侧检验 p < 0.05
                zt, _ = thr_z(A[w1][:, [j]], DB[w1][:, [j]], DB[w2][:, [j]], s_pos, FRAC_PLANT)
                zr = reg_z(A[w1][:, [j]], B[w1][:, [j]], B[w2][:, [j]], s_pos, FRAC_PLANT)
                detect["thr"] += int(abs(zt[0]) > 1.959964)
                detect["reg"] += int(abs(zr[0]) > 1.959964)
            tr = np.array(truth)
            denom = float(np.mean(np.abs(tr)))
            rel = {}
            for m, v in est.items():
                e = np.array(v) - tr
                e = e[~np.isnan(e)]
                rel[m] = float(math.sqrt(np.mean(e ** 2)) / denom) if len(e) and denom > 0 else None
            rows.append({"label": LABELS[j], "direction": "up" if sign > 0 else "down", "mean_truth": float(np.mean(tr)),
                         "rel_rmse": rel, "ratio_missing": missing,
                         "mean_err": {m: float(np.nanmean(np.array(v) - tr)) for m, v in est.items()},
                         "pred_err": {m: float(np.mean(v)) for m, v in pred.items()},
                         "detect_rate": {m: v / r for m, v in detect.items()}})
    med = {m: (float(np.median([x["rel_rmse"][m] for x in rows if x["rel_rmse"][m] is not None]))
               if any(x["rel_rmse"][m] is not None for x in rows) else None) for m in ("thr", "ratio", "naive")}

    def corr(m):
        a = [x["pred_err"][m] for x in rows]
        b = [x["mean_err"][m] for x in rows]
        return float(np.corrcoef(a, b)[0, 1]) if len(rows) > 2 and np.std(a) > 0 and np.std(b) > 0 else None
    return {"labels": len(eligible), "cells": len(rows), "median_rel_rmse": med,
            "thr_beats_ratio": bool(med["thr"] is not None and med["ratio"] is not None and med["thr"] < med["ratio"]),
            "pred_vs_actual_corr": {"ratio": corr("ratio"), "thr": corr("thr")},
            "median_detect_rate": {m: float(np.median([x["detect_rate"][m] for x in rows])) for m in ("thr", "reg")} if rows else None,
            "rows": rows}


def item_level(A, DB) -> dict:
    """逐条：A 与「B 按 0 判」、A 与「B 按全样本对齐的门槛判」的翻转比例和 Cohen κ 中位数。"""
    out = {"flip_b0": [], "flip_bmatched": [], "kappa_b0": [], "kappa_bmatched": []}
    for j in range(A.shape[1]):
        a = A[:, j] == 1
        if a.sum() < MIN_EVENTS:
            continue
        for key, b in (("b0", DB[:, j] > 0), ("bmatched", DB[:, j] > match_tau(DB[:, j], int(a.sum())))):
            out["flip_" + key].append(float((a != b).mean()))
            po = float((a == b).mean())
            pe = float(a.mean() * b.mean() + (1 - a.mean()) * (1 - b.mean()))
            out["kappa_" + key].append((po - pe) / (1 - pe) if pe < 1 else 1.0)
    return {k: (round(float(np.median(v)), 4) if v else None) for k, v in out.items()} | {"labels": len(out["flip_b0"])}


# ---------------------------------------------------------------- K4 与只描述

def majority(ds):
    return np.sum([d > 0 for d in ds], axis=0) >= 2


def k4(runs: dict, usable: set) -> dict:
    out = {}
    sw = {s[0]: s for s in SWITCHES}
    for name, (members, switches) in PANELS.items():
        if not all(m in usable for m in members):
            out[name] = {"status": "not computable (member missing or degenerate)"}
            continue
        base = majority([runs[m] for m in members])
        res = {}
        for sid in switches:
            _, _, a, b = sw[sid]
            if b not in usable:
                res[sid] = {"status": "not computable"}
                continue
            new = majority([runs[b] if m == a else runs[m] for m in members])
            single_a, single_b = runs[a] > 0, runs[b] > 0
            ok = ~np.isnan(np.stack([runs[m] for m in members] + [runs[b]])).any((0, 2))
            ev = [j for j in range(K) if max(base[ok, j].sum(), new[ok, j].sum(), single_a[ok, j].sum(),
                                             single_b[ok, j].sum()) >= MIN_EVENTS]
            dp = float(np.mean(np.abs(new[ok][:, ev].mean(0) - base[ok][:, ev].mean(0))))
            ds_ = float(np.mean(np.abs(single_b[ok][:, ev].mean(0) - single_a[ok][:, ev].mean(0))))
            res[sid] = {"panel_mean_abs_dq": round(dp, 5), "single_mean_abs_dq": round(ds_, 5),
                        "ratio": round(dp / ds_, 4) if ds_ > 0 else None, "labels": len(ev)}
        out[name] = res
    ratios = [v["ratio"] for p in out.values() if isinstance(p, dict) for v in p.values()
              if isinstance(v, dict) and v.get("ratio") is not None]
    return {"panels": out, "ratios": ratios, "median_ratio": float(np.median(ratios)) if ratios else None,
            "holds": bool(len(ratios) >= 4 and float(np.median(ratios)) <= 0.5)}


def run_profile(d, G) -> dict:
    ok = ~np.isnan(d).any(1)
    y = d[ok] > 0
    gi = G[ok]
    has = gi.any(1)
    f1 = []
    for j in range(K):
        g = gi[has, j]
        if g.sum() < MIN_GOLD_F1:
            continue
        p = y[has, j]
        tp, fp, fn = int((p & g).sum()), int((p & ~g).sum()), int((~p & g).sum())
        if 2 * tp + fp + fn:
            f1.append(2 * tp / (2 * tp + fp + fn))
    return {"n_ok": int(ok.sum()), "labels_per_comment": round(float(y.sum(1).mean()), 3),
            "neutral_share": round(float(y[:, -1].mean()), 4), "macro_f1": round(float(np.mean(f1)), 4) if f1 else None,
            "f1_labels": len(f1)}


def flips_by_r(da, db, Rs) -> dict:
    ok = ~np.isnan(da).any(1) & ~np.isnan(db).any(1)
    fl = (da[ok] > 0) != (db[ok] > 0)
    r = Rs[ok]
    bins = {"r=0": r == 0, "0<r<.5": (r > 0) & (r < 0.5), ".5<=r<1": (r >= 0.5) & (r < 1), "r=1": r == 1}
    return {k: {"cells": int(m.sum()), "flip_rate": round(float(fl[m].mean()), 5) if m.sum() else None} for k, m in bins.items()}


# ---------------------------------------------------------------- 总分析

def analyze(rows: list, runs: dict, sizes=SIZES, r_splits=R_SPLITS, r_plant=R_PLANT) -> dict:
    """runs：运行名 → d（n × 28，按样本顺序）或 None。"""
    G, Rs = gold_arrays(rows)
    deg = {k: degenerate(v) for k, v in runs.items() if v is not None}
    usable = {k for k, v in runs.items() if v is not None and not deg[k]}
    out = {"n_sample": len(rows), "runs_present": sorted(k for k, v in runs.items() if v is not None),
           "degenerate": {k: v for k, v in deg.items() if v}, "profiles": {k: run_profile(runs[k], G) for k in sorted(usable)}}
    # K1
    reruns = {}
    for rid, a, b in RERUNS:
        if a in usable and b in usable:
            res = k1_pair(runs[a], runs[b])
            reruns[rid] = {"significant": res["significant"], "tested": res["tested"], "share": round(res["share"], 4),
                           "flips": int(((runs[a] > 0) != (runs[b] > 0)).sum())}
    ref = max(reruns.items(), key=lambda kv: kv[1]["share"]) if reruns else None
    k1 = {}
    for sid, kind, a, b in SWITCHES:
        if a not in usable or b not in usable:
            k1[sid] = {"status": "not testable"}
            continue
        if ref is None:
            k1[sid] = {"status": "no rerun reference"}
            continue
        res = k1_pair(runs[a], runs[b])
        p = t42.fisher_greater(res["significant"], res["tested"], res["significant"] + ref[1]["significant"],
                               res["tested"] + ref[1]["tested"])
        k1[sid] = {"kind": kind, "significant": res["significant"], "tested": res["tested"], "share": round(res["share"], 4),
                   "fisher_p_one_sided": float(f"{p:.3g}"), "n_docs": res["n_docs"],
                   "exceeds_noise": bool(res["significant"] > 0 and res["share"] > ref[1]["share"] and p < 0.05),
                   "rows": res["rows"]}
    ups = [v for s, v in k1.items() if s.startswith("U") and "exceeds_noise" in v]
    out["K1"] = {"reruns": reruns, "reference": ref[0] if ref else None, "switches": k1, "testable_upgrades": len(ups),
                 "upgrades_exceeding": sum(v["exceeds_noise"] for v in ups),
                 "holds": bool(len(ups) >= 4 and sum(v["exceeds_noise"] for v in ups) >= 0.8 * len(ups))}
    # K2
    k2 = {}
    for sid, kind, a, b in SWITCHES:
        k2[sid] = (k2_pair(runs[a], runs[b], G) | {"kind": kind}) if a in usable and b in usable else {"status": "not testable"}
    judged = {s: v for s, v in k2.items() if "share_c" in v and v["mean_abs_dq"] >= MIN_DQ_K2 and not math.isnan(v["share_c"])}
    wins = sum(v["share_c"] > v["share_d"] for v in judged.values())
    med_c = float(np.median([v["share_c"] for v in judged.values()])) if judged else None
    out["K2"] = {"switches": k2, "judged": sorted(judged), "criterion_wins": wins, "median_share_c": med_c,
                 "holds": bool(len(judged) >= 6 and wins >= 0.8 * len(judged) and med_c >= 0.8)}
    # K3
    k3a, k3b, items = {}, {}, {}
    for sid, kind, a, b in SWITCHES:
        if a not in usable or b not in usable:
            k3a[sid] = k3b[sid] = {"status": "not testable"}
            continue
        ok = ~np.isnan(runs[a]).any(1) & ~np.isnan(runs[b]).any(1)
        A = (runs[a][ok] > 0).astype(np.int8)
        B = (runs[b][ok] > 0).astype(np.int8)
        DB = runs[b][ok]
        k3a[sid] = k3a_pair(A, B, DB, sizes=sizes, r=r_splits)
        k3b[sid] = k3b_pair(A, DB, G[ok], r=r_plant)
        items[sid] = item_level(A, DB)
    ta = [v for v in k3a.values() if "controlled" in v]
    tb = [v for v in k3b.values() if "thr_beats_ratio" in v]
    out["K3"] = {"K3a": k3a, "K3b": k3b, "item_level": items,
                 "K3a_holds": bool(ta) and all(v["controlled"] for v in ta),
                 "K3b_holds": bool(tb) and sum(v["thr_beats_ratio"] for v in tb) >= 0.8 * len(tb),
                 "testable": len(ta)}
    out["K3"]["holds"] = bool(out["K3"]["K3a_holds"] and out["K3"]["K3b_holds"])
    # K4
    out["K4"] = k4(runs, usable)
    # 只描述：翻转按评分者比例
    out["flips_by_r"] = {sid: flips_by_r(runs[a], runs[b], Rs) for sid, kind, a, b in SWITCHES if a in usable and b in usable}
    return out


# ---------------------------------------------------------------- 输出

def yes(b):
    return "成立" if b else "不成立"


def fmt(x, nd=3):
    return "–" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def write_md(o: dict, path: str) -> None:
    L = ["# T66 · 结果（按 artifacts/t66_criterion_plan.md 执行）", "",
         f"生成时间：{datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}；样本 {o['n_sample']} 条。", "",
         "## 判定", "", "| 项 | 结果 | 判定 |", "|---|---|---|",
         f"| K1 推广（主要） | 可检验的版本升级 {o['K1']['testable_upgrades']} 个，超过噪声 {o['K1']['upgrades_exceeding']} 个；"
         f"参照 {o['K1']['reference']} | {yes(o['K1']['holds'])} |",
         f"| K2 机制（主要） | 进入判定 {len(o['K2']['judged'])} 个，share_c > share_d 的 {o['K2']['criterion_wins']} 个；"
         f"share_c 中位数 {fmt(o['K2']['median_share_c'])} | {yes(o['K2']['holds'])} |",
         f"| K3 门槛对齐（主要） | K3a {yes(o['K3']['K3a_holds'])}，K3b {yes(o['K3']['K3b_holds'])}（可检验 {o['K3']['testable']} 个） | "
         f"{yes(o['K3']['holds'])} |",
         f"| K4 投票缓冲（次要） | ρ = {o['K4']['ratios']}，中位数 {fmt(o['K4']['median_ratio'])} | {yes(o['K4']['holds'])} |", ""]
    if o["degenerate"]:
        L += ["退化的运行（不进检验）：" + "；".join(f"{k}：{', '.join(v)}" for k, v in o["degenerate"].items()), ""]
    L += ["## 各运行概况", "", "| 运行 | 成功条数 | 每条标签数 | neutral 比例 | 宏平均 F1 |", "|---|---|---|---|---|"]
    for k, v in o["profiles"].items():
        L.append(f"| {k} | {v['n_ok']} | {v['labels_per_comment']} | {v['neutral_share']} | {v['macro_f1']} |")
    L += ["", "## K1", "",
          "重跑：" + "；".join(f"{k} 显著 {v['significant']}/{v['tested']}，翻转 {v['flips']} 格" for k, v in o["K1"]["reruns"].items()), "",
          "| 换法 | 显著/检验 | 比例 | 单侧 Fisher p | 超过噪声 |", "|---|---|---|---|---|"]
    for s, v in o["K1"]["switches"].items():
        L.append(f"| {s} | {v.get('significant', '–')}/{v.get('tested', '–')} | {v.get('share', '–')} | "
                 f"{v.get('fisher_p_one_sided', '–')} | {v.get('exceeds_noise', v.get('status'))} |")
    L += ["", "## K2", "",
          "| 换法 | 平均 \\|Δq\\| | share_c | share_d | 命中与虚报同向 | 中位 \\|Δc\\| | 中位 \\|Δd′\\| | 中位 \\|ΔAUC\\| |",
          "|---|---|---|---|---|---|---|---|"]
    for s, v in o["K2"]["switches"].items():
        if "share_c" in v:
            L.append(f"| {s} | {100 * v['mean_abs_dq']:.2f} pp | {fmt(v['share_c'])} | {fmt(v['share_d'])} | {v['co_move']}/{v['co_move_of']} | "
                     f"{fmt(v['median_abs_dc'])} | {fmt(v['median_abs_dd'])} | {fmt(v['median_abs_dauc'])} |")
        else:
            L.append(f"| {s} | {v['status']} |  |  |  |  |  |  |")
    L += ["", "## K3", "",
          "| 换法 | K3a：bridge_thr 关心格子平均 | 受控 | K3b：相对 RMSE 中位数（门槛对齐 / 按比例 / 直接比较） | 门槛对齐更准 | "
          "检出率中位数（门槛对齐 / 回归桥接） | 逐条：翻转与 κ（B 按 0 判 → 对齐后） |", "|---|---|---|---|---|---|---|"]
    for s in o["K3"]["K3a"]:
        a, b, it = o["K3"]["K3a"][s], o["K3"]["K3b"][s], o["K3"]["item_level"].get(s, {})
        if "controlled" in a:
            m, dr = b["median_rel_rmse"], b.get("median_detect_rate") or {}
            L.append(f"| {s} | {a['bridge_thr_focus_mean']} | {a['controlled']} | {fmt(m['thr'])} / {fmt(m['ratio'])} / {fmt(m['naive'])} | "
                     f"{b['thr_beats_ratio']} | {fmt(dr.get('thr'), 2)} / {fmt(dr.get('reg'), 2)} | "
                     f"{it.get('flip_b0')} → {it.get('flip_bmatched')}；κ {it.get('kappa_b0')} → {it.get('kappa_bmatched')} |")
        else:
            L.append(f"| {s} | {a['status']} |  |  |  |  |  |")
    L += ["", "## K4", "", "```", json.dumps(o["K4"]["panels"], ensure_ascii=False, indent=1), "```", ""]
    io.open(path, "w", encoding="utf-8", newline="\n").write("\n".join(L) + "\n")


def jsonable(o):
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return None if np.isnan(o) else float(o)
    if isinstance(o, float) and math.isnan(o):
        return None
    if isinstance(o, np.bool_):
        return bool(o)
    return o


# ---------------------------------------------------------------- 自检

def synth(n=3000, seed=1, shift=True):
    """合成：28 类，金标准比例 1%–30%；两把尺子辨别力相同（等方差高斯），新尺子逐类挪门槛（有升有降）。
    评分者：每条 3 位，金标准正例上各自以 0.8 的概率选，负例上以 0.03 的概率选。"""
    rng = np.random.default_rng(seed)
    p = np.linspace(0.01, 0.3, K)
    truth = rng.random((n, K)) < p
    rows = []
    for i in range(n):
        ratings = []
        for r in range(3):
            ratings.append({"rater_id": str(r), "labels": [LABELS[j] for j in range(K) if rng.random() < (0.8 if truth[i, j] else 0.03)]})
        rows.append({"record_id": f"s{i}", "text": "x", "ratings": ratings})
    item = rng.normal(size=(n, K))                          # 文本本身的含糊程度：两把尺子共享

    def inst(c, noise_seed):
        return 2.0 * truth + 0.8 * item + 0.6 * np.random.default_rng(noise_seed).normal(size=(n, K)) - c
    cA = 1.0 + 0.4 * np.sin(np.arange(K))
    cB = cA + (0.5 * np.cos(3 * np.arange(K)) if shift else 0.0)
    dA = inst(cA, 11)
    dB = inst(cB, 11) + 0.15 * np.random.default_rng(12).normal(size=(n, K))
    return rows, dA, dB


def self_test() -> int:
    rows, dA, dB = synth()
    runs = {lab: None for s in SWITCHES for lab in s[2:]} | {lab: None for r in RERUNS for lab in r[1:]}
    # 所有换法都用同一对合成尺子；重跑 = 新尺子加极小噪声
    for sid, kind, a, b in SWITCHES:
        runs[a], runs[b] = dA, dB
    for rid, a, b in RERUNS:
        runs[a] = dB
        runs[b] = dB + 1e-4 * np.random.default_rng(5).normal(size=dB.shape)
    # 1) 与 t34.analyze 逐位一致（naive、bridge_reg 等），同一种子、同一尺寸
    A = (dA > 0).astype(np.int8)
    B = (dB > 0).astype(np.int8)
    mine = k3a_pair(A, B, dB, sizes=(400, 1000), r=12, seed=7)["results"]
    ref = t34.analyze(A, B, sizes=(400, 1000), r=12, seed=7)
    for size in ref:
        for f in ref[size]:
            for m in t34.METHODS:
                assert mine[size][f][m] == ref[size][f][m], (size, f, m, mine[size][f][m], ref[size][f][m])
    # 2) 全流程：挪门槛 → K1、K2 成立；门槛对齐受控、比按比例换算准
    o = analyze(rows, runs, sizes=(1000, None), r_splits=40, r_plant=40)
    assert o["K1"]["holds"], o["K1"]["switches"]["U1"]
    assert o["K2"]["holds"], {k: (v.get("share_c"), v.get("share_d")) for k, v in o["K2"]["switches"].items()}
    k3a = o["K3"]["K3a"]["U1"]
    assert k3a["bridge_thr_focus_mean"] <= 0.15, k3a["bridge_thr_focus_mean"]
    assert o["K3"]["K3b"]["U1"]["thr_beats_ratio"], o["K3"]["K3b"]["U1"]["median_rel_rmse"]
    assert o["K3"]["item_level"]["U1"]["flip_bmatched"] <= o["K3"]["item_level"]["U1"]["flip_b0"]
    # 3) 什么也没变（新尺子 = 旧尺子加极小噪声）：K1 不成立
    rows0, dA0, _ = synth(shift=False)
    runs0 = dict(runs)
    for sid, kind, a, b in SWITCHES:
        runs0[a], runs0[b] = dA0, dA0 + 1e-4 * np.random.default_rng(9).normal(size=dA0.shape)
    for rid, a, b in RERUNS:
        runs0[a], runs0[b] = dA0, dA0 + 1e-4 * np.random.default_rng(8).normal(size=dA0.shape)
    o0 = analyze(rows0, runs0, sizes=(1000,), r_splits=10, r_plant=10)
    assert not o0["K1"]["holds"] and not o0["K2"]["judged"], (o0["K1"]["upgrades_exceeding"], o0["K2"]["judged"])
    # 4) 投票缓冲：组员各自带独立噪声，换一个组员（挪门槛）时投票组的变化小于单个模型
    rng = np.random.default_rng(3)
    runs4 = {k: None for k in runs}
    for name, (members, switches) in PANELS.items():
        for m in members:
            runs4[m] = dA + 0.8 * rng.normal(size=dA.shape)
    for sid, kind, a, b in SWITCHES:
        if runs4.get(a) is not None and sid in {x for p in PANELS.values() for x in p[1]}:
            runs4[b] = runs4[a] + (dB - dA)
    k4o = k4(runs4, {k for k, v in runs4.items() if v is not None})
    assert len(k4o["ratios"]) == 6 and 0 < k4o["median_ratio"] < 0.8, k4o["ratios"]
    # 5) 退化规则、门槛函数
    assert degenerate(np.full((50, K), 5.0)) and not degenerate(dA)
    s = np.array([3.0, 1.0, 2.0, 0.5])
    assert match_tau(s, 2) == 1.5 and match_tau(s, 0) == 4.0 and match_tau(s, 4) == -0.5
    write_md(o, os.devnull)
    json.dumps(jsonable(o))
    print("自检通过：安慰剂部分与 t34.analyze 逐位一致；只挪门槛时 K1、K2 成立，门槛对齐受控且比按比例换算准，"
          f"对齐后翻转变少（{o['K3']['item_level']['U1']['flip_b0']} → {o['K3']['item_level']['U1']['flip_bmatched']}）；"
          f"组员各不相同时投票缓冲 ρ 中位数 {k4o['median_ratio']:.2f}；什么也没变时 K1 不成立、K2 无可判换法；退化规则与门槛函数正确；"
          f"输出能写。（合成：share_c {o['K2']['switches']['U1']['share_c']:.3f}、share_d {o['K2']['switches']['U1']['share_d']:.3f}；"
          f"K3a 关心格子平均 {k3a['bridge_thr_focus_mean']}；K3b 相对 RMSE {o['K3']['K3b']['U1']['median_rel_rmse']}；"
          f"检出率 {o['K3']['K3b']['U1']['median_detect_rate']}）")
    return 0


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
    rows = load_sample()
    ids = [r["record_id"] for r in rows]
    names = sorted({lab for s in SWITCHES for lab in s[2:]} | {lab for r in RERUNS for lab in r[1:]})
    runs = {k: load_run(k, ids) for k in names}
    o = analyze(rows, runs)
    os.makedirs(paths.ARTIFACTS, exist_ok=True)
    json.dump(jsonable(o), io.open(os.path.join(paths.ARTIFACTS, "t66_criterion.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    write_md(o, os.path.join(paths.ARTIFACTS, "t66_criterion.md"))
    print(f"已写出 artifacts/t66_criterion.{{md,json}}：K1 {o['K1']['holds']}，K2 {o['K2']['holds']}，K3 {o['K3']['holds']}，K4 {o['K4']['holds']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
