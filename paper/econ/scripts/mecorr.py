# -*- coding: utf-8 -*-
"""测量误差校正：DSL 式设计型矩校正（主方法）、PPI 式校正（对照）、OLS、ORIV（仅作带假设的对照）。

线性回归 y = z'β + u 的矩条件是 m(β) = z (y − z'β)。z 里有一部分（如等级哑变量）只能用大模型测，
真实值只在金标准样本（盲标，入样概率 π 已知且 > 0）上有。设计型校正用「预测值的矩 + 金标准上的去偏项」：

    m̃_i(β) = ẑ_i (y_i − ẑ_i'β) + (R_i / π_i) · [ z_i (y_i − z_i'β) − ẑ_i (y_i − ẑ_i'β) ]

只要 π 已知，E[m̃(β)] = E[m(β)]，所以无论 ẑ 预测得好不好，估计都无偏（双稳健思路，Egami 等，2023）；
ẑ 越接近真实值，方差越小。解 Σ m̃_i(β) = 0 得 β = A⁻¹ b，
    A = Σ[ẑẑ' + (R/π)(zz' − ẑẑ')]，  b = Σ[ẑy + (R/π)(zy − ẑy)]，
方差用三明治 V = A⁻¹ (Σ m̃ m̃') A⁻ᵀ。

两种 ẑ：
  PPI 式：ẑ 直接用大模型的标签（独热编码）
  DSL 式：ẑ 用在金标准上交叉拟合的 P(真实类别 | 大模型类别, 层)，金标准内部用折外预测，避免过拟合

ORIV（Gillen、Snowberg、Yariv，2019）要求两次测量的误差是经典误差、彼此独立。
等级误判、技能漏抽都是非经典误差（误差与真实值相关），此时 IV 有偏（Kane、Rouse、Staiger，1999；
Black、Berger、Scott，2000；Haider、Stephens，2025），所以这里只作带假设的对照，不作主方法。

本文件按公式自行实现；是否再用官方 R 包 dsl 对照，见执行路径决策第 8 项。
运行 `python mecorr.py` 做合成数据自检。
"""
from __future__ import annotations

import numpy as np


def ols(y: np.ndarray, Z: np.ndarray):
    """OLS + HC1 稳健标准误。"""
    beta, *_ = np.linalg.lstsq(Z, y, rcond=None)
    e = y - Z @ beta
    n, k = Z.shape
    bread = np.linalg.pinv(Z.T @ Z)
    meat = (Z * e[:, None]).T @ (Z * e[:, None])
    V = bread @ meat @ bread * n / (n - k)
    return beta, np.sqrt(np.diag(V))


def design_corrected(y: np.ndarray, Zhat: np.ndarray, Ztrue: np.ndarray, R: np.ndarray, pi: np.ndarray):
    """设计型矩校正。Ztrue 在非金标准行可以是任意值（会乘以 R = 0）。返回 (β, 标准误)。"""
    w = np.where(R == 1, 1.0 / np.where(R == 1, pi, 1.0), 0.0)
    A = Zhat.T @ Zhat + (Ztrue * w[:, None]).T @ Ztrue - (Zhat * w[:, None]).T @ Zhat
    b = Zhat.T @ y + (Ztrue * w[:, None]).T @ y - (Zhat * w[:, None]).T @ y
    beta = np.linalg.solve(A, b)
    eh, et = y - Zhat @ beta, y - Ztrue @ beta
    M = Zhat * eh[:, None] + w[:, None] * (Ztrue * et[:, None] - Zhat * eh[:, None])
    Ainv = np.linalg.inv(A)
    V = Ainv @ (M.T @ M) @ Ainv.T
    return beta, np.sqrt(np.diag(V))


def crossfit_probs(model_cat: np.ndarray, strata: np.ndarray, true_cat: np.ndarray, R: np.ndarray, pi: np.ndarray,
                   n_cat: int, folds: int = 5, alpha: float = 1.0, seed: int = 0) -> np.ndarray:
    """交叉拟合 P(真实类别 | 大模型类别, 层)。
    在金标准上按 1/π 加权计数（权重归一到均值 1），加平滑并向「只看大模型类别」的估计收缩。
    金标准内的样本用折外估计，其余样本用全部金标准的估计。strata 取 0..S-1 的整数。返回 n × n_cat。"""
    n = len(model_cat)
    gold = np.flatnonzero(R == 1)
    rng = np.random.default_rng(seed)
    fold_of = np.full(n, -1)
    fold_of[gold] = rng.permutation(len(gold)) % folds
    S = int(strata.max()) + 1

    def fit(idx):
        w = 1.0 / pi[idx]
        w = w / w.mean()
        base = np.full((n_cat, n_cat), alpha)
        np.add.at(base, (model_cat[idx], true_cat[idx]), w)
        base /= base.sum(axis=1, keepdims=True)
        t = np.zeros((S, n_cat, n_cat))
        np.add.at(t, (strata[idx], model_cat[idx], true_cat[idx]), w)
        return (t + alpha * n_cat * base[None]) / (t.sum(axis=2, keepdims=True) + alpha * n_cat)

    P = np.empty((n, n_cat))
    out = fold_of < 0
    tab = fit(gold)
    P[out] = tab[strata[out], model_cat[out]]
    for k in range(folds):
        m = fold_of == k
        if m.any():
            tk = fit(gold[fold_of[gold] != k])
            P[m] = tk[strata[m], model_cat[m]]
    return P


def oriv(y: np.ndarray, x1: np.ndarray, x2: np.ndarray, W: np.ndarray):
    """ORIV：把「x1 用 x2 作工具」和「x2 用 x1 作工具」两套方程堆叠成一个 2SLS，按样本聚类求标准误。
    W 是外生控制变量（含常数），两套方程各自一份。返回 (x 的系数, 标准误)。仅在误差为经典误差时一致。"""
    n = len(y)
    Y = np.concatenate([y, y])
    X = np.concatenate([x1, x2])
    Zi = np.concatenate([x2, x1])
    Wc = np.vstack([np.hstack([W, np.zeros_like(W)]), np.hstack([np.zeros_like(W), W])])
    D = np.column_stack([X, Wc])
    Zm = np.column_stack([Zi, Wc])
    PzD = Zm @ np.linalg.lstsq(Zm, D, rcond=None)[0]
    beta = np.linalg.lstsq(PzD, Y, rcond=None)[0]
    e = Y - D @ beta
    bread = np.linalg.pinv(PzD.T @ PzD)
    g = PzD * e[:, None]
    gc = g[:n] + g[n:]                                   # 同一条样本的两行聚成一类
    V = bread @ (gc.T @ gc) @ bread
    return float(beta[0]), float(np.sqrt(V[0, 0]))


def _selftest(reps: int = 200, seed: int = 7) -> None:
    """合成数据自检：类别型回归变量被「向中间压缩」地误判，金标准是简单随机样本。
    检查：OLS 有偏；PPI 式与 DSL 式近似无偏、95% 区间覆盖率接近 95%；DSL 式区间不比 PPI 式宽。
    另检查 ORIV 在经典误差下能纠正衰减。"""
    rng = np.random.default_rng(seed)
    K, N, n = 5, 8000, 400
    beta_true = np.array([-0.25, 0.35, 0.75, 1.0])           # 相对第 2 类（初级）：实习、中级、高级、专家
    C = np.array([[.70, .25, .05, .00, .00], [.05, .80, .15, .00, .00], [.00, .08, .84, .08, .00],
                  [.00, .00, .20, .75, .05], [.00, .00, .05, .35, .60]])   # 两端容易被判成中间
    CS = np.stack([(C + s * np.eye(K)) / (1 + s) for s in range(3)])     # 层越高（证据越强）误判越少
    onehot = lambda v: np.eye(K)[v][:, [0, 2, 3, 4]]
    res = {k: [] for k in ("ols", "ppi", "dsl")}
    cover = {"ppi": 0, "dsl": 0}
    width = {"ppi": [], "dsl": []}
    j = 3                                                      # 「高级 vs 初级」在设计矩阵里的列
    for _ in range(reps):
        H = rng.choice(K, size=N, p=[.05, .35, .40, .17, .03])
        S = rng.integers(0, 3, size=N)
        cum = CS[S, H].cumsum(axis=1)
        M = (rng.random(N)[:, None] > cum).sum(axis=1).clip(0, K - 1)
        y = 9.0 + onehot(H) @ beta_true + rng.normal(0, .35, N)
        Zt = np.column_stack([np.ones(N), onehot(H)])
        Zm = np.column_stack([np.ones(N), onehot(M)])
        R = np.zeros(N, int)
        R[rng.choice(N, n, replace=False)] = 1
        pi = np.full(N, n / N)
        res["ols"].append(ols(y, Zm)[0][j])
        b, s = design_corrected(y, Zm, Zt, R, pi)
        res["ppi"].append(b[j]); cover["ppi"] += abs(b[j] - beta_true[2]) <= 1.96 * s[j]; width["ppi"].append(1.96 * s[j])
        P = crossfit_probs(M, S, H, R, pi, K, seed=int(rng.integers(1 << 30)))
        Zd = np.column_stack([np.ones(N), P[:, [0, 2, 3, 4]]])
        b, s = design_corrected(y, Zd, Zt, R, pi)
        res["dsl"].append(b[j]); cover["dsl"] += abs(b[j] - beta_true[2]) <= 1.96 * s[j]; width["dsl"].append(1.96 * s[j])
    t = beta_true[2]
    print(f"合成数据：真实的高级岗溢价 {t:.3f}（N = {N}，金标准 n = {n}，重复 {reps} 次）")
    for k in ("ols", "ppi", "dsl"):
        extra = f"  覆盖率 {cover[k] / reps:.3f}  平均半宽 {np.mean(width[k]):.3f}" if k in cover else ""
        print(f"  {k:4s} 均值 {np.mean(res[k]):.3f}  偏差 {np.mean(res[k]) - t:+.3f}{extra}")
    assert abs(np.mean(res["ols"]) - t) > 0.05, "OLS 应有明显偏差"
    for k in ("ppi", "dsl"):
        assert abs(np.mean(res[k]) - t) < 0.02, f"{k} 应近似无偏"
        assert 0.90 <= cover[k] / reps <= 0.99, f"{k} 的覆盖率应接近 95%"
    assert np.mean(width["dsl"]) <= np.mean(width["ppi"]) * 1.02, "DSL 式区间不应比 PPI 式宽"

    b_or, b_o = [], []
    for _ in range(100):
        x = rng.normal(0, 1, 5000)
        yy = 1 + 0.5 * x + rng.normal(0, 1, 5000)
        x1, x2 = x + rng.normal(0, .8, 5000), x + rng.normal(0, .8, 5000)
        b_or.append(oriv(yy, x1, x2, np.ones((5000, 1)))[0])
        b_o.append(ols(yy, np.column_stack([np.ones(5000), x1]))[0][1])
    print(f"ORIV（经典误差）：真实 0.500 | OLS {np.mean(b_o):.3f} | ORIV {np.mean(b_or):.3f}")
    assert abs(np.mean(b_or) - 0.5) < 0.02 and np.mean(b_o) < 0.4
    print("自检通过")


if __name__ == "__main__":
    _selftest()
