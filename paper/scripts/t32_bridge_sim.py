# -*- coding: utf-8 -*-
"""T32 · 中途换了抽取模型，两个时间窗还能不能比：桥接换算的仿真

场景
----
第 1 窗当年用旧尺子 A 抽过（结果存档，A 可能已经下线），第 2 窗用新尺子 B 抽。问：某个技能的出现率在两窗之间变了没有？
直接拿 A 的读数和 B 的读数比，就是差异性错分：第 6 章（A3）已经表明它会报出假变化，而且样本越大越糟。

几种办法。每种对每个技能给一个 p 值，再用门禁同一套 BH 控制 FDR（直接调用仓库的 two_proportion_z、
two_sided_p_value、benjamini_hochberg_rejections，口径与 A3 一致）：

  naive        A(窗 1) vs B(窗 2)，两比例 z：现状做法
  remeasure    B 重抽整个窗 1，再 B vs B：最干净，也最贵（窗 1 全部重抽）
  bridge_only  B 只重抽窗 1 里随机的 n 条，B(样本) vs B(窗 2)：不用旧结果
  bridge_ppi   同上，再用 A 对整个窗 1 的存档读数修正：θ = Ā(窗 1 全部) + mean_样本(B − A)（PPI，λ = 1）
  bridge_reg   两阶段抽样的回归估计（= PPI++ 的调参版本）：θ = B̄(样本) + β·(Ā(窗 1 全部) − Ā(样本))，β = cov(A,B)/var(A)
               只要求「重抽的样本是随机的」和「B 对两窗的误差一样」，不要求误抽少、不要求两把尺子的错误独立，也不要人工
  ratio        比例换算：k = Ā(样本)/B̄(样本)，把窗 2 换到 A 的尺度 k·q̂₂，再和 Ā(窗 1) 比：要求两把尺子的误抽结构成比例
               （精确率不同就有偏），稀有技能上比值还有小样本偏差
  gold_ppi     不桥接，两窗各标 m 条人工金标准，用 PPI++ 估真实出现率再比：要人工

另做一组：latent_class。三把尺子量同一窗，按「错误条件独立」做潜类估计（Egami & Shin 一类不要金标准的方法依赖这个假设），
看其中两把尺子的错误相关（例如一个是另一个蒸馏出来的）时，估出的真实出现率偏多少。

用法（在 paper/ 下，用后端的 Python）：
  python scripts/t32_bridge_sim.py --self-test     自检：z 与仓库实现逐值相同；回归估计无偏、方差公式对得上；潜类在独立时能还原
  python scripts/t32_bridge_sim.py --quick         少量重复，先看趋势
  python scripts/t32_bridge_sim.py                 正式运行，写 artifacts/bridge_sim.{json,md}
"""
from __future__ import annotations

import argparse
import io
import json
import math
import os
import statistics
import sys

import numpy as np

import paths  # 同目录的 paths.py：论文脚本共用路径

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, paths.BACKEND_SRC)
from artifex.evolution.detect import two_proportion_z, two_sided_p_value  # noqa: E402
from artifex.evolution.pipeline import benjamini_hochberg_rejections  # noqa: E402

OUT = paths.ARTIFACTS
SEED = 20261029
FDR_Q = 0.05
K = 200                                  # 每轮检验的技能数（一个 BH 家族），与 A3 相同
PREV = (0.02, 0.40)                      # 真实出现率：对数均匀，长尾
SENS = {"A": 0.50, "B": 0.40}            # 两把尺子平均的检出率（1 − 漏抽率）：不对称度 0.10，超过 A3b 每窗 1,000 条时的临界 0.08
SENS_SD = 0.12                           # 检出率在技能之间的离散
# 误抽水平：抽出的技能里有多少是真的（T5 双标：DeepSeek、4B 对两位标注员并集都约 0.65）。
# 两把尺子精确率相同时，比例换算在总体层面恰好无偏（k·q_B 与 q_A 成比例），所以主场景让两者不同
PRECISION = {"A": 0.65, "B": 0.80}
METHODS = ("naive", "remeasure", "bridge_only", "bridge_ppi", "bridge_reg", "ratio", "gold_ppi")
BRIDGE_METHODS = ("bridge_only", "bridge_ppi", "bridge_reg", "ratio")
# 重抽样本里 A、B 各至少抽到这么多次，才对这个技能用桥接估计量的 z 检验。
# 原因：稀有技能在小样本里只出现一两次，PPI 类估计量的分布离散、尾巴重，正态近似失效（λ=1 时 z 的标准差可到 2）。
# 次数不够的技能（包括旧窗口里根本没有的新技能）改用 Fisher 精确检验：B 在重抽样本里的计数 vs B 在窗 2 的计数。
# 只比 B 自己，不依赖正态近似，新技能从 0 涨上来也能检出（10-29 冒烟测试发现，只标「没法检验」会让新技能永远测不出）
MIN_BRIDGE_EVENTS = 10


# ---------------------------------------------------------------- 数据生成

def skill_params(rng, k=K):
    """每个技能：真实出现率 p，A、B 的检出率和误抽率。误抽率是尺子的属性，按窗 1 的出现率定，之后不随真实变化而变。"""
    p = np.exp(rng.uniform(math.log(PREV[0]), math.log(PREV[1]), k))
    out = {"p": p}
    for m, s in SENS.items():
        sens = np.clip(rng.normal(s, SENS_SD, k), 0.05, 0.95)
        out[f"sens_{m}"] = sens
        out[f"fpr_{m}"] = fpr_for(sens, p, PRECISION[m])
    return out


def fpr_for(sens, p, precision):
    """给定检出率、出现率和目标精确率，反推误抽率：precision = s·p / (s·p + f·(1−p))。"""
    return np.clip(sens * p * (1 / precision - 1) / (1 - p), 0, 0.5)


def measure(rng, y, sens, fpr, shared, coupling):
    """一把尺子的读数（0/1）。shared 是同一 (岗位, 技能) 上各尺子共用的随机数：coupling 越大，两把尺子错得越像。"""
    u = np.where(rng.random(y.shape) < coupling, shared, rng.random(y.shape))
    return (u < np.where(y == 1, sens, fpr)).astype(np.int8)


def window(rng, n, p, prm, coupling):
    y = (rng.random((n, p.size)) < p).astype(np.int8)
    shared = rng.random(y.shape)
    return y, measure(rng, y, prm["sens_A"], prm["fpr_A"], shared, coupling), measure(rng, y, prm["sens_B"], prm["fpr_B"], shared, coupling)


# ---------------------------------------------------------------- 检验

def pooled_z(c1, n1, c2, n2):
    """与仓库 two_proportion_z 逐值相同的向量版（自检核对）：(p₂ − p₁)/se，合并比例为 0 或 1 时记 0。"""
    c1, c2 = np.asarray(c1, float), np.asarray(c2, float)
    pooled = (c1 + c2) / (n1 + n2)
    se = np.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n2))
    ok = (pooled > 0) & (pooled < 1) & (se > 0)
    return np.where(ok, (c2 / n2 - c1 / n1) / np.where(ok, se, 1), 0.0)


def pvalues(z):
    return np.array([two_sided_p_value(float(v)) for v in z])


def bh(p):
    return benjamini_hochberg_rejections({f"s{i:03d}": float(v) for i, v in enumerate(p)}, false_discovery_rate=FDR_Q)


def fisher_two_sided(c1: int, n1: int, c2: int, n2: int) -> float:
    """2×2 表的 Fisher 精确检验（双侧）：第一组 n1 中 c1 个、第二组 n2 中 c2 个。对数空间里算超几何分布。"""
    k, n = c1 + c2, n1 + n2
    if k == 0 or k == n:
        return 1.0
    lo, hi = max(0, k - n2), min(k, n1)
    def logp(x):
        return (math.lgamma(n1 + 1) - math.lgamma(x + 1) - math.lgamma(n1 - x + 1)
                + math.lgamma(n2 + 1) - math.lgamma(k - x + 1) - math.lgamma(n2 - k + x + 1)
                - math.lgamma(n + 1) + math.lgamma(k + 1) + math.lgamma(n - k + 1))
    obs = logp(c1)
    return min(1.0, sum(math.exp(logp(x)) for x in range(lo, hi + 1) if logp(x) <= obs + 1e-9))


def z_from_p(p: float, sign: float) -> float:
    """把双侧 p 值换成同样显著程度的 z（带方向），好和其他技能一起走同一套 p 值与 BH。"""
    if p >= 1.0 or sign == 0:
        return 0.0
    return math.copysign(statistics.NormalDist().inv_cdf(1 - max(p, 1e-300) / 2), sign)


def wald(diff, var):
    var = np.asarray(var, float)
    ok = np.isfinite(diff) & (var > 0)
    return np.where(ok, diff / np.sqrt(np.where(ok, var, 1)), 0.0)


def sample_moments(a, b):
    n = a.shape[0]
    ma, mb = a.mean(0), b.mean(0)
    va, vb = a.var(0, ddof=1), b.var(0, ddof=1)
    cov = ((a - ma) * (b - mb)).sum(0) / (n - 1)
    return ma, mb, va, vb, cov


def regression_estimate(x_all, x_s, y_s):
    """两阶段抽样的回归估计（PPI++）：用全体的 x 修正样本里 y 的均值。返回 (估计, ρ²)。
    ρ² 按样本量做「调整 R²」式的修正（小样本里 ρ̂² 偏大，会把方差估小）。"""
    n = x_s.shape[0]
    mx_s, my_s, vx, vy, cov = sample_moments(x_s, y_s)
    beta = np.where(vx > 0, cov / np.where(vx > 0, vx, 1), 0.0)
    rho2 = np.where((vx > 0) & (vy > 0), cov ** 2 / np.where((vx > 0) & (vy > 0), vx * vy, 1), 0.0)
    rho2 = 1 - (1 - rho2) * (n - 1) / max(n - 2, 1)
    return my_s + beta * (x_all.mean(0) - mx_s), np.clip(rho2, 0, 0.99)


def method_z(rng, A1, B1, B2, Y1, Y2, frac, m_gold):
    """各办法的 z（新窗减旧窗）。A1、B1 是窗 1 上两把尺子的读数（B1 只有被重抽的行算数），B2 是窗 2 上 B 的读数。"""
    N1, N2 = A1.shape[0], B2.shape[0]
    n = max(2, int(round(frac * N1)))
    idx = rng.choice(N1, n, replace=False)
    a_s, b_s = A1[idx], B1[idx]
    c_a1, c_b1, c_b2 = A1.sum(0), B1.sum(0), B2.sum(0)
    q2 = c_b2 / N2
    z = {"naive": pooled_z(c_a1, N1, c_b2, N2), "remeasure": pooled_z(c_b1, N1, c_b2, N2),
         "bridge_only": pooled_z(b_s.sum(0), n, c_b2, N2)}

    def pooled_var(theta):
        pool = np.clip((theta * N1 + c_b2) / (N1 + N2), 0.5 / (N1 + N2), 1 - 0.5 / (N1 + N2))
        return pool * (1 - pool)

    # PPI（λ = 1）：Var ≈ var(B−A)/n + (2cov(A,B) − var(A))/N₁。var(B) 用合并比例估，免得稀有技能在小样本里 B−A 全为 0、方差被估成 0
    ma_s, mb_s, va_s, vb_s, cov_s = sample_moments(a_s, b_s)
    theta = A1.mean(0) + (mb_s - ma_s)
    s2 = pooled_var(theta)
    va_all = A1.var(0, ddof=1)
    var_d = np.maximum(s2 + va_all - 2 * cov_s, 0)
    v = np.maximum(var_d / n + (2 * cov_s - va_all) / N1, s2 / N1) + s2 / N2
    z["bridge_ppi"] = wald(q2 - theta, v)
    # 回归估计 / PPI++：Var ≈ σ²_B·((1 − ρ²)/n + ρ²/N₁)
    theta, rho2 = regression_estimate(A1, a_s, b_s)
    s2 = pooled_var(theta)
    z["bridge_reg"] = wald(q2 - theta, s2 * ((1 - rho2) / n + rho2 / N1) + s2 / N2)
    # 比例换算：D = Ā(窗 1) − k·q̂₂，k = Ā(样本)/B̄(样本)；方差用 delta 法
    k = np.where(mb_s > 0, ma_s / np.where(mb_s > 0, mb_s, 1), np.nan)
    g = [np.ones(K), -q2 / np.where(mb_s > 0, mb_s, 1), ma_s * q2 / np.where(mb_s > 0, mb_s, 1) ** 2, -k]
    cov = {(0, 0): va_all / N1, (1, 1): va_s / n, (2, 2): vb_s / n, (1, 2): cov_s / n,
           (0, 1): va_all / N1, (0, 2): cov_s / N1, (3, 3): q2 * (1 - q2) / N2}
    var = sum(g[i] * g[j] * c * (1 if i == j else 2) for (i, j), c in cov.items())
    z["ratio"] = -wald(A1.mean(0) - k * q2, var)        # 统一成「新窗减旧窗」的方向
    # 人工金标准：两窗各 m 条，PPI++ 估真实出现率
    th, vs = [], []
    for X, Y in ((A1, Y1), (B2, Y2)):
        g_idx = rng.choice(X.shape[0], m_gold, replace=False)
        t, r2 = regression_estimate(X, X[g_idx], Y[g_idx])
        th.append(t)
        vs.append(r2)
    pbar = np.clip((th[0] + th[1]) / 2, 0.5 / m_gold, 1 - 0.5 / m_gold)
    s2 = pbar * (1 - pbar)
    z["gold_ppi"] = wald(th[1] - th[0], sum(s2 * ((1 - r2) / m_gold + r2 / X_n) for r2, X_n in zip(vs, (N1, N2))))
    testable = (a_s.sum(0) >= MIN_BRIDGE_EVENTS) & (b_s.sum(0) >= MIN_BRIDGE_EVENTS)
    cb_s = b_s.sum(0)
    exact = np.array([0.0 if t else z_from_p(fisher_two_sided(int(cb_s[j]), n, int(c_b2[j]), N2), c_b2[j] / N2 - cb_s[j] / n)
                      for j, t in enumerate(testable)])
    for mth in BRIDGE_METHODS:
        z[mth] = np.where(testable, z[mth], exact)
    z["_testable_share"] = float(testable.mean())        # 用桥接估计量的技能比例；其余用精确检验
    return z, n


# ---------------------------------------------------------------- 场景

def run_scenario(rng, n_window, coupling, fracs, trials, change_share=0.0, change_rel=0.5, m_gold=150):
    """change_share = 0：全部原假设为真（安慰剂）；> 0：这么多比例的技能真实出现率变化 ±change_rel（一半升一半降）。"""
    prm = skill_params(rng)
    p1 = prm["p"]
    changed = np.zeros(K, bool)
    p2 = p1.copy()
    if change_share > 0:
        ids = rng.choice(K, int(round(change_share * K)), replace=False)
        changed[ids] = True
        p2[ids[: len(ids) // 2]] *= 1 + change_rel
        p2[ids[len(ids) // 2:]] *= 1 - change_rel
    stats = {f: {mth: {"rejections": 0, "false": 0, "true": 0, "any_false": 0, "fdp_sum": 0.0} for mth in METHODS} for f in fracs}
    testable = {f: 0.0 for f in fracs}
    for _ in range(trials):
        Y1, A1, B1 = window(rng, n_window, p1, prm, coupling)
        Y2, _, B2 = window(rng, n_window, p2, prm, coupling)
        for f in fracs:
            z, _n = method_z(rng, A1, B1, B2, Y1, Y2, f, m_gold)
            testable[f] += z["_testable_share"] / trials
            for mth in METHODS:
                rej = bh(pvalues(z[mth]))
                ids = np.array([int(s[1:]) for s in rej], int)
                false = int((~changed[ids]).sum()) if ids.size else 0
                s = stats[f][mth]
                s["rejections"] += len(rej)
                s["false"] += false
                s["true"] += len(rej) - false
                s["any_false"] += int(false > 0)
                s["fdp_sum"] += false / max(len(rej), 1)
    k1 = int(changed.sum())
    res = {}
    for f in fracs:
        res[str(f)] = {"_testable_share": round(testable[f], 3)}
        for mth in METHODS:
            s = stats[f][mth]
            res[str(f)][mth] = {
                "fdr": round(s["fdp_sum"] / trials, 4),
                "share_trials_any_false": round(s["any_false"] / trials, 4),
                "false_per_trial": round(s["false"] / trials, 3),
                "power": round(s["true"] / (trials * k1), 4) if k1 else None}
    return {"n_window": n_window, "coupling": coupling, "trials": trials, "change_share": change_share,
            "change_rel": change_rel if change_share else 0.0, "m_gold_per_window": m_gold, "by_bridge_share": res}


def variance_table(rng, couplings=(0.0, 0.4, 0.7, 0.9), eps=(0.5, 1.0)):
    """用一个中等出现率的技能，估文档层面 A、B 读数的相关 ρ，并给出「方差不超过全量重测的 (1+ε) 倍」需要重抽的比例：
    n/N ≥ (1 − ρ²)/(1 + ε − ρ²)。"""
    prm = {"sens_A": np.array([SENS["A"]]), "sens_B": np.array([SENS["B"]])}
    p = np.array([0.10])
    for m in "AB":
        prm[f"fpr_{m}"] = fpr_for(prm[f"sens_{m}"], p, PRECISION[m])
    rows = []
    for c in couplings:
        _, A, B = window(rng, 400000, p, prm, c)
        rho = float(np.corrcoef(A[:, 0], B[:, 0])[0, 1])
        rows.append({"coupling": c, "rho": round(rho, 3),
                     **{f"bridge_share_eps{e}": round((1 - rho ** 2) / (1 + e - rho ** 2), 3) for e in eps},
                     **{f"bridge_share_ppi_lambda1_eps{e}": round(float((B[:, 0] - A[:, 0]).var() / B[:, 0].var())
                                                                  / (float((B[:, 0] - A[:, 0]).var() / B[:, 0].var()) + e), 3)
                        for e in eps}})
    return rows


def ratio_bias(rng, trials=400, n_window=1000, frac=0.3, precisions_B=(0.65, 0.80, 0.95), rel=0.5):
    """真实出现率 10% → 15% 时，比例换算估出的变化（换算到 A 的尺度）偏多少。分两部分：
    总体层面的偏差（样本无穷大时也在）：只在两把尺子误抽结构不成比例（精确率不同）时出现；
    小样本偏差：比值 Ā/B̄ 本身有偏，求差时被放大。回归估计（换到 B 的尺度比）两者都没有，一并列出对照。"""
    out = []
    p1 = np.array([0.10])
    p2 = p1 * (1 + rel)
    sA, sB = np.array([SENS["A"]]), np.array([SENS["B"]])
    fA = fpr_for(sA, p1, PRECISION["A"])
    for precB in precisions_B:
        fB = fpr_for(sB, p1, precB)
        prm = {"sens_A": sA, "sens_B": sB, "fpr_A": fA, "fpr_B": fB}
        qa = lambda p: sA[0] * p + fA[0] * (1 - p)      # noqa: E731
        qb = lambda p: sB[0] * p + fB[0] * (1 - p)      # noqa: E731
        truth_A = qa(p2[0]) - qa(p1[0])
        pop = qa(p1[0]) / qb(p1[0]) * qb(p2[0]) - qa(p1[0])
        est, reg = [], []
        for _ in range(trials):
            _, A1, B1 = window(rng, n_window, p1, prm, 0.0)
            _, _, B2 = window(rng, n_window, p2, prm, 0.0)
            idx = rng.choice(n_window, int(frac * n_window), replace=False)
            est.append(A1[idx].mean() / max(B1[idx].mean(), 1e-9) * B2.mean() - A1.mean())
            t, _ = regression_estimate(A1, A1[idx], B1[idx])
            reg.append(B2.mean() - t[0])
        truth_B = qb(p2[0]) - qb(p1[0])
        out.append({"precision_A": PRECISION["A"], "precision_B": precB,
                    "true_change_A_scale": round(float(truth_A), 5),
                    "ratio_population_bias": round(float(pop / truth_A - 1), 3),
                    "ratio_bias_bridge_300": round(float(np.mean(est) / truth_A - 1), 3),
                    "regression_bias_B_scale": round(float(np.mean(reg) / truth_B - 1), 3)})
    return out


def latent_class(X, iters=300):
    """二分类潜类模型（Dawid–Skene 的二值版）：各尺子的错误在给定真值后条件独立。X: (n, J)。返回估计的出现率。"""
    n, J = X.shape
    p, s, f = 0.3, np.full(J, 0.7), np.full(J, 0.1)
    for _ in range(iters):
        l1 = p * np.prod(np.where(X == 1, s, 1 - s), axis=1)
        l0 = (1 - p) * np.prod(np.where(X == 1, f, 1 - f), axis=1)
        w = l1 / np.maximum(l1 + l0, 1e-300)
        p = float(np.clip(w.mean(), 1e-6, 1 - 1e-6))
        s = np.clip((w[:, None] * X).sum(0) / max(w.sum(), 1e-9), 1e-4, 1 - 1e-4)
        f = np.clip(((1 - w)[:, None] * X).sum(0) / max((1 - w).sum(), 1e-9), 1e-4, 1 - 1e-4)
    if s.mean() < f.mean():                 # 标签对调：取「1 = 有这个技能」那一侧
        p = 1 - p
    return p


def latent_class_bias(rng, n=3000, trials=60, couplings=(0.0, 0.5, 0.8), p_true=(0.05, 0.15, 0.30)):
    """三把尺子：A、它的「蒸馏学生」A′（与 A 共用随机数，coupling 越大越像）、独立的 C。看潜类估计的出现率偏多少。"""
    rows = []
    for c in couplings:
        for p in p_true:
            est = []
            for _ in range(trials):
                y = (rng.random(n) < p).astype(np.int8)
                shared = rng.random(n)
                sA, sC = 0.5, 0.45
                fA = fpr_for(sA, p, PRECISION["A"])
                fC = fpr_for(sC, p, PRECISION["B"])
                a = (shared < np.where(y == 1, sA, fA)).astype(np.int8)
                u = np.where(rng.random(n) < c, shared, rng.random(n))
                a2 = (u < np.where(y == 1, sA, fA)).astype(np.int8)
                cc = (rng.random(n) < np.where(y == 1, sC, fC)).astype(np.int8)
                est.append(latent_class(np.stack([a, a2, cc], 1)))
            rows.append({"coupling_A_Aprime": c, "p_true": p, "latent_class_mean": round(float(np.mean(est)), 4),
                         "relative_bias": round(float(np.mean(est) / p - 1), 3)})
    return rows


# ---------------------------------------------------------------- 自检

def self_test() -> int:
    rng = np.random.default_rng(1)
    # 0. Fisher 精确检验与已知值相符；p 与 z 的换算可逆
    # 3/10 vs 7/10：P(X=x) = C(10,x)C(10,10−x)/C(20,10)，不大于 P(X=3) 的是 x ∈ {0,1,2,3,7,8,9,10}，合计 0.1789
    assert abs(fisher_two_sided(3, 10, 7, 10) - 0.17890) < 1e-4
    assert fisher_two_sided(0, 100, 0, 500) == 1.0 and fisher_two_sided(0, 150, 25, 500) < 0.01
    assert abs(two_sided_p_value(z_from_p(0.05, 1)) - 0.05) < 1e-9 and z_from_p(1.0, 1) == 0.0
    # 1. 向量版 z 与仓库实现逐值相同
    for _ in range(300):
        n1, n2 = int(rng.integers(5, 500)), int(rng.integers(5, 500))
        c1, c2 = int(rng.integers(0, n1 + 1)), int(rng.integers(0, n2 + 1))
        assert abs(pooled_z([c1], n1, [c2], n2)[0] - two_proportion_z(c1, n1, c2, n2)) < 1e-12
    # 2. 回归估计对「B 读整个窗 1」无偏，方差公式对得上
    prm = {"sens_A": np.array([0.5]), "sens_B": np.array([0.4]), "fpr_A": np.array([0.03]), "fpr_B": np.array([0.02])}
    p = np.array([0.1])
    for c in (0.0, 0.8):
        th, pred, truth = [], [], []
        for _ in range(3000):
            _, A, B = window(rng, 1000, p, prm, c)
            idx = rng.choice(1000, 300, replace=False)
            t, r2 = regression_estimate(A, A[idx], B[idx])
            th.append(t[0])
            sb = B[idx, 0].var(ddof=1)
            pred.append(sb * ((1 - r2[0]) / 300 + r2[0] / 1000))
            truth.append(B[:, 0].mean())
        qB = 0.1 * 0.4 + 0.9 * 0.02
        assert abs(np.mean(th) - qB) < 3 * np.std(th) / math.sqrt(len(th)), ("回归估计有偏", c, np.mean(th), qB)
        assert 0.85 < np.var(th) / np.mean(pred) < 1.15, ("方差公式对不上", c, np.var(th), np.mean(pred))
    # 3. 潜类：三把尺子错误条件独立时能还原出现率
    est = latent_class_bias(np.random.default_rng(2), n=4000, trials=20, couplings=(0.0,), p_true=(0.15,))[0]
    assert abs(est["relative_bias"]) < 0.10, est
    print("自检通过：向量版 z 与仓库 two_proportion_z 逐值相同；回归估计（PPI++）在错误独立和高度相关两种情况下都无偏、"
          "方差公式与实测相差 15% 以内；潜类模型在错误条件独立时能还原出现率。")
    return 0


# ---------------------------------------------------------------- 输出

def write_md(o: dict, path: str) -> None:
    L = []
    w = L.append
    c = o["config"]
    w("# T32 · 换了抽取模型之后，两个时间窗还能不能比（仿真）\n")
    w("> 由 `scripts/t32_bridge_sim.py` 生成。门禁的 z 检验与 BH 直接调用仓库实现，口径与 A3 一致。")
    w(f"> 每族 {c['skills']} 个技能；真实出现率对数均匀 {c['prevalence']}；A、B 平均检出率 {c['sensitivity']}（不对称度 0.10）；"
      f"精确率（抽出的技能里有多少是真的）{c['precision']}；FDR 名义水平 {c['fdr_q']}；每格 {c['trials']} 轮；seed {c['seed']}。\n")
    w("**办法**：naive = A(窗 1) vs B(窗 2)；remeasure = B 重抽整个窗 1；bridge_only = B 只重抽窗 1 的随机样本；"
      "bridge_ppi = 样本 + A 的存档读数，PPI（λ=1）；**bridge_reg = 样本 + A 的存档读数，回归估计（PPI++）**；"
      "ratio = 比例换算；gold_ppi = 两窗各标 150 条人工金标准。\n")
    w(f"桥接类办法（bridge_*、ratio）对重抽样本里 A、B 各至少出现 {o['config']['min_bridge_events']} 次的技能用各自的估计量做 z 检验；"
      "其余技能（包括旧窗口里没有的新技能）改用 Fisher 精确检验比较 B 在重抽样本和窗 2 里的计数。"
      "「可检验」一列是用估计量检验的技能所占比例。\n")
    w("## 一、安慰剂（全部技能都没有真实变化）：报出的都是假变化\n")
    w("表中是 FDR（报出的变化里假的占多少，名义上限 5%）；括号里是「至少报出一处假变化」的轮次比例。\n")
    for sc in o["placebo"]:
        w(f"### 每窗 {sc['n_window']:,} 条，两把尺子错误的耦合 {sc['coupling']}\n")
        w("| 重抽比例 | 可检验 | " + " | ".join(METHODS) + " |")
        w("|---|---:|" + "---:|" * len(METHODS))
        for f, r in sc["by_bridge_share"].items():
            w(f"| {float(f):.0%} | {r['_testable_share']:.0%} | "
              + " | ".join(f"{r[m]['fdr']:.3f} ({r[m]['share_trials_any_false']:.2f})" for m in METHODS) + " |")
        w("")
    w("## 二、混合场景（10% 的技能真实出现率变化 ±50%）：误报和检出\n")
    for sc in o["mixed"]:
        w(f"### 每窗 {sc['n_window']:,} 条，耦合 {sc['coupling']}\n")
        w("| 重抽比例 | 可检验 | " + " | ".join(f"{m} FDR / 检出率" for m in METHODS) + " |")
        w("|---|---:|" + "---:|" * len(METHODS))
        for f, r in sc["by_bridge_share"].items():
            w(f"| {float(f):.0%} | {r['_testable_share']:.0%} | "
              + " | ".join(f"{r[m]['fdr']:.3f} / {r[m]['power']:.2f}" for m in METHODS) + " |")
        w("")
    w("## 三、要重抽多少：方差不超过全量重测的 (1+ε) 倍\n")
    w("回归估计（PPI++）：n/N ≥ (1 − ρ²)/(1 + ε − ρ²)，ρ 是同一份岗位上 A、B 读数的相关。λ=1 的 PPI 对照列在后面。\n")
    w("| 耦合 | ρ | 回归估计 ε=0.5 | 回归估计 ε=1 | PPI(λ=1) ε=0.5 | PPI(λ=1) ε=1 |")
    w("|---:|---:|---:|---:|---:|---:|")
    for r in o["bridge_share"]:
        w(f"| {r['coupling']} | {r['rho']} | {r['bridge_share_eps0.5']:.0%} | {r['bridge_share_eps1.0']:.0%} | "
          f"{r['bridge_share_ppi_lambda1_eps0.5']:.0%} | {r['bridge_share_ppi_lambda1_eps1.0']:.0%} |")
    w("\n## 四、真实出现率 10% → 15% 时，各办法估出的变化偏多少\n")
    w("比例换算的偏差分两部分：总体层面的（样本无穷大也在，只在两把尺子精确率不同时出现）和小样本的（重抽 300 条时比值本身有偏）。"
      "回归估计比的是 B 尺度上的变化，两部分都没有。\n")
    w("| A 精确率 | B 精确率 | A 尺度真实变化 | 比例换算：总体偏差 | 比例换算：重抽 300 条 | 回归估计：重抽 300 条 |")
    w("|---:|---:|---:|---:|---:|---:|")
    for r in o["ratio_bias"]:
        w(f"| {r['precision_A']:.2f} | {r['precision_B']:.2f} | {r['true_change_A_scale']} | {r['ratio_population_bias']:+.1%} | "
          f"{r['ratio_bias_bridge_300']:+.1%} | {r['regression_bias_B_scale']:+.1%} |")
    w("\n## 五、不要金标准的潜类估计：两把尺子错误相关时偏多少\n")
    w("三把尺子：A、与 A 错误耦合的 A′（模拟蒸馏学生）、独立的 C。潜类模型假设三者错误条件独立。\n")
    w("| A 与 A′ 的耦合 | 真实出现率 | 潜类估计 | 相对偏差 |")
    w("|---:|---:|---:|---:|")
    for r in o["latent_class"]:
        w(f"| {r['coupling_A_Aprime']} | {r['p_true']} | {r['latent_class_mean']} | {r['relative_bias']:+.1%} |")
    io.open(path, "w", encoding="utf-8").write("\n".join(L) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    rng = np.random.default_rng(SEED)
    trials = 40 if a.quick else 200
    fracs = (0.1, 0.3, 0.5)
    placebo = [run_scenario(rng, n, c, fracs, trials) for n in (300, 1000, 3000) for c in (0.0, 0.7)]
    mixed = [run_scenario(rng, n, c, fracs, trials, change_share=0.10) for n in (1000, 3000) for c in (0.0, 0.7)]
    o = {"config": {"skills": K, "prevalence": f"LogUniform{PREV}", "sensitivity": SENS, "sensitivity_sd": SENS_SD,
                    "precision": PRECISION, "fdr_q": FDR_Q, "seed": SEED, "trials": trials,
                    "min_bridge_events": MIN_BRIDGE_EVENTS,
                    "gate": "two_proportion_z / two_sided_p_value / benjamini_hochberg_rejections（仓库实现）"},
         "placebo": placebo, "mixed": mixed,
         "bridge_share": variance_table(rng), "ratio_bias": ratio_bias(rng),
         "latent_class": latent_class_bias(rng, trials=20 if a.quick else 60)}
    name = "bridge_sim_quick" if a.quick else "bridge_sim"
    json.dump(o, io.open(os.path.join(OUT, f"{name}.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    write_md(o, os.path.join(OUT, f"{name}.md"))
    print(f"已写出 artifacts/{name}.{{json,md}}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
