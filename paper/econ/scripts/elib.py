# -*- coding: utf-8 -*-
"""经济学分析共用的工具：读面板、设计矩阵、OLS 与影响函数、配对差、自助法、检验、写结果。

配对差的做法：同一批招聘、同一个工资，分别用两把尺子的读数做回归；两组系数之差的方差
用两组回归逐条样本的影响函数相减后求平方和（联合三明治，按招聘聚类），再乘 n / (n − k)。
"""
from __future__ import annotations

import collections
import hashlib
import io
import json
import math
import os

import numpy as np

import epaths

LEVELS = ("intern", "junior", "intermediate", "senior", "expert")
LV4 = {"intern": 0, "junior": 1, "intermediate": 2, "senior": 3, "expert": 3}     # 专家并入高级及以上
LV_COLS = ("intern", "intermediate", "senior_plus")                             # 基准：初级
LV_CN = {"intern": "实习", "intermediate": "中级", "senior_plus": "高级及以上"}
DK = ("social", "character", "cognitive", "writing", "customer_service", "project_management",
      "people_management", "financial", "computer", "software", "language")
FOCAL = ("cognitive", "social", "character", "computer", "software")
DK_CN = {"social": "社交", "character": "品格", "cognitive": "认知", "computer": "通用办公软件", "software": "专门软件与编程",
         "writing": "写作", "customer_service": "客户服务", "project_management": "项目管理", "people_management": "人员管理",
         "financial": "财务", "language": "语言"}
BIG3 = ("广州", "深圳", "上海")
DRY_SEED = 20261112


# —— 读写 ——
def rows(path: str):
    with io.open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def load_panel() -> list:
    return list(rows(epaths.PANEL))


def write_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text if text.endswith("\n") else text + "\n")


def write_json(path: str, obj) -> None:
    write_text(path, json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True))


def sha256_file(path: str) -> str:
    return hashlib.sha256(io.open(path, "rb").read()).hexdigest()


def out_paths(tag: str, dry: bool):
    """正式结果放 outputs/，打乱工资的预演放 outputs/_dry/（不入库）。返回 (json 路径, md 路径)。"""
    d = os.path.join(epaths.OUT, "_dry") if dry else epaths.OUT
    return os.path.join(d, tag + ".json"), os.path.join(d, tag + ".md")


def guard(tag: str, final: bool, dry: bool) -> None:
    """只看一次：正式结果已经存在就拒绝重跑；不带 --final 也不带 --dry 时不做任何分析。"""
    if final == dry:
        raise SystemExit("请二选一：--dry（工资随机打乱，只为检查代码）或 --final（正式结果，只跑一次）")
    if final and os.path.exists(out_paths(tag, False)[0]):
        raise SystemExit(f"正式结果已经存在（outputs/{tag}.json）：每项分析只看一次，不重跑")


def outcome(y: np.ndarray, dry: bool) -> np.ndarray:
    """预演时把工资在样本内随机打乱：代码路径相同，但结果没有任何信息。"""
    return np.random.default_rng(DRY_SEED).permutation(y) if dry else y


def banner(dry: bool) -> str:
    return "> ⚠️ **预演（DRY RUN）：工资已随机打乱，下面的数字没有任何意义，只用来检查代码。**\n" if dry else ""


# —— 变量 ——
def lv4(reading):
    """尺子的读数 → 0 实习 / 1 初级 / 2 中级 / 3 高级及以上；读数缺失或等级无效返回 None。"""
    if not reading:
        return None
    return LV4.get(reading.get("lv"))


def exp_bucket(v) -> str:
    if v is None:
        return "未写"
    return "0" if v == 0 else "1-2" if v <= 2 else "3-4" if v <= 4 else "5+"


def edu_cat(v) -> str:
    return "未写" if v is None else str(v)


def city_group(c: str) -> str:
    return c if c in BIG3 else "其他"


def level_matrix(lv) -> np.ndarray:
    lv = np.asarray(lv)
    return np.column_stack([lv == 0, lv == 2, lv == 3]).astype(float)


def cat_matrix(readings, cats=DK) -> np.ndarray:
    return np.array([[1.0 if c in (r.get("c") or ()) else 0.0 for c in cats] for r in readings])


def fe_matrix(values, min_count: int = 5):
    """类别 → 哑变量。条数不足 min_count 的类别并成一类；条数最多的一类作基准。返回 (矩阵, 列名)。"""
    cnt = collections.Counter(values)
    small = {k for k, v in cnt.items() if v < min_count}
    vals = ["_并类" if v in small else v for v in values]
    cnt = collections.Counter(vals)
    order = sorted(cnt, key=lambda k: (-cnt[k], str(k)))
    rest = [k for k in order[1:] if not (k == "_并类" and cnt[k] < min_count)]   # 并类后仍不足的归入基准
    if not rest:
        return np.zeros((len(vals), 0)), []
    return np.column_stack([[1.0 if v == k else 0.0 for v in vals] for k in rest]), [str(k) for k in rest]


def design(lv, fes, cats=None):
    """Z = [常数, 等级 3 列, (技能类别), 固定效应…]。列号：1 实习、2 中级、3 高级及以上；技能类别从第 4 列起。"""
    parts = [np.ones((len(lv), 1)), level_matrix(lv)]
    if cats is not None:
        parts.append(cats)
    parts += [m for m in fes if m.shape[1]]
    return np.column_stack(parts)


# —— 估计 ——
def fit(y: np.ndarray, Z: np.ndarray, w=None):
    """（加权）OLS。返回 beta、标准误（HC1）、逐条样本对系数的影响 G（n × k）、R²。"""
    n, k = Z.shape
    w = np.ones(n) if w is None else np.asarray(w, float)
    Zw = Z * w[:, None]
    Ainv = np.linalg.pinv(Z.T @ Zw)
    beta = Ainv @ (Zw.T @ y)
    e = y - Z @ beta
    G = (Zw * e[:, None]) @ Ainv.T
    se = np.sqrt(n / max(1, n - k) * np.einsum("ij,ij->j", G, G))
    ybar = float(np.sum(w * y) / np.sum(w))
    r2 = 1.0 - float(np.sum(w * e * e) / np.sum(w * (y - ybar) ** 2))
    return beta, se, G, r2


def diff_se(Ga: np.ndarray, ja: int, Gb: np.ndarray, jb: int, k: int) -> float:
    n = Ga.shape[0]
    d = Ga[:, ja] - Gb[:, jb]
    return float(np.sqrt(n / max(1, n - k) * (d @ d)))


def p_norm(z: float) -> float:
    return float(math.erfc(abs(z) / math.sqrt(2.0)))


def chi2_sf(x: float, df: int) -> float:
    """卡方分布的右尾概率（整数自由度的闭式）。"""
    if x <= 0:
        return 1.0
    if df % 2 == 0:
        term, s = 1.0, 1.0
        for j in range(1, df // 2):
            term *= (x / 2.0) / j
            s += term
        return float(math.exp(-x / 2.0) * s)
    s, term = 0.0, 1.0
    for j in range((df - 1) // 2):
        term = term * x / (2 * j + 1) if j else 1.0
        s += term
    return float(math.erfc(math.sqrt(x / 2.0)) + math.sqrt(2.0 * x / math.pi) * math.exp(-x / 2.0) * s)


def wald_diff(ba, Ga, bb, Gb, cols, k: int):
    """联合检验：cols 这几列系数在两把尺子之间都相等。返回 (W, 自由度, p)。"""
    n = Ga.shape[0]
    d = ba[list(cols)] - bb[list(cols)]
    D = Ga[:, list(cols)] - Gb[:, list(cols)]
    V = n / max(1, n - k) * (D.T @ D)
    W = float(d @ np.linalg.pinv(V) @ d)
    return W, len(cols), chi2_sf(W, len(cols))


def holm(pvals: dict) -> dict:
    """Holm 校正。输入 {名字: p}，返回 {名字: 校正后的 p}。"""
    order = sorted(pvals, key=lambda k: pvals[k])
    m, out, run = len(order), {}, 0.0
    for i, k in enumerate(order):
        run = max(run, min(1.0, (m - i) * pvals[k]))
        out[k] = run
    return out


def boot(n: int, reps: int, seed: int):
    rng = np.random.default_rng(seed)
    for _ in range(reps):
        yield rng.integers(0, n, n)


def pct_ci(xs, lo=2.5, hi=97.5):
    xs = np.asarray(xs, float)
    return float(np.percentile(xs, lo)), float(np.percentile(xs, hi))


def coef(b, s, j) -> dict:
    return {"b": round(float(b[j]), 4), "se": round(float(s[j]), 4)}


def dstat(d: float, se: float) -> dict:
    z = d / se if se > 0 else float("nan")
    return {"d": round(float(d), 4), "se": round(float(se), 4), "lo": round(float(d - 1.96 * se), 4),
            "hi": round(float(d + 1.96 * se), 4), "p": float(f"{p_norm(z):.3g}") if se > 0 else None}


def fmt(x, nd=3, sign=False) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    return f"{x:+.{nd}f}" if sign else f"{x:.{nd}f}"


def fmt_p(p) -> str:
    if p is None:
        return "—"
    return "< 0.001" if p < 0.001 else f"{p:.3f}"


def _selftest(seed: int = 11) -> None:
    """合成数据自检（`python elib.py`）：
    1. 配对差的标准误（不含小样本修正）等于把两个回归堆叠成一个、按招聘聚类的三明治标准误；
    2. 加权的 fit 与直接解加权正规方程一致；
    3. 卡方右尾概率与常用临界值一致；
    4. Holm 校正与手算一致。"""
    rng = np.random.default_rng(seed)
    n = 3000
    lv_a = rng.integers(0, 4, n)
    lv_b = np.where(rng.random(n) < 0.7, lv_a, rng.integers(0, 4, n))
    fe = [np.eye(5)[rng.integers(0, 5, n)][:, 1:]]
    y = 9 + 0.3 * (lv_a == 2) + 0.7 * (lv_a == 3) + rng.normal(0, 0.4, n)
    Za, Zb = design(lv_a, fe), design(lv_b, fe)
    k = Za.shape[1]
    ba, _, Ga, _ = fit(y, Za)
    bb, _, Gb, _ = fit(y, Zb)
    # 1. 堆叠：[y; y] 对块对角的 [Za 0; 0 Zb]，按招聘聚类（同一条招聘的两行是一类）
    Y = np.concatenate([y, y])
    X = np.block([[Za, np.zeros_like(Zb)], [np.zeros_like(Za), Zb]])
    B = np.linalg.solve(X.T @ X, X.T @ Y)
    E = Y - X @ B
    S = X * E[:, None]
    Sc = S[:n] + S[n:]
    Xinv = np.linalg.inv(X.T @ X)
    V = Xinv @ (Sc.T @ Sc) @ Xinv
    for j in (2, 3):
        c = np.zeros(2 * k)
        c[j], c[k + j] = -1.0, 1.0
        stacked = float(np.sqrt(c @ V @ c))
        mine = diff_se(Ga, j, Gb, j, k) / np.sqrt(n / (n - k))     # 去掉 diff_se 里的小样本修正再比
        assert abs(stacked - mine) < 1e-10, (j, stacked, mine)
        assert abs((B[k + j] - B[j]) - (bb[j] - ba[j])) < 1e-10
    # 2. 加权
    w = rng.uniform(0.5, 2.0, n)
    bw = fit(y, Za, w)[0]
    direct = np.linalg.solve((Za * w[:, None]).T @ Za, (Za * w[:, None]).T @ y)
    assert np.allclose(bw, direct, atol=1e-10)
    # 3. 卡方右尾概率（5% 临界值）
    for x, df in ((3.841459, 1), (5.991465, 2), (7.814728, 3), (9.487729, 4)):
        assert abs(chi2_sf(x, df) - 0.05) < 1e-5, (x, df, chi2_sf(x, df))
    # 4. Holm
    h = holm({"a": 0.01, "b": 0.04, "c": 0.03})
    assert abs(h["a"] - 0.03) < 1e-12 and abs(h["c"] - 0.06) < 1e-12 and abs(h["b"] - 0.06) < 1e-12, h
    print("elib 自检通过：配对差标准误 = 堆叠回归按招聘聚类的标准误；加权回归、卡方尾概率、Holm 校正都正确")


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    _selftest()
