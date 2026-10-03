# -*- coding: utf-8 -*-
"""A3b · 不对称度的临界阈值在哪？给出可操作的门禁规则。"""
from __future__ import annotations
import io, json, os, sys
import paths  # 同目录的 paths.py：论文脚本共用路径
sys.path.insert(0, paths.BACKEND_SRC)
import numpy as np
from artifex.evolution.detect import two_proportion_z, two_sided_p_value
from artifex.evolution.pipeline import benjamini_hochberg_rejections

OUT = paths.ARTIFACTS
Q, NS, NT, SEED = 0.05, 200, 400, 20261001

def fdp(n, e1, e2, prev, rng, delta=0.01):
    q1 = prev*(1-e1)+(1-prev)*delta
    q2 = prev*(1-e2)+(1-prev)*delta
    tot = 0
    for _ in range(NT):
        c1, c2 = rng.binomial(n, q1), rng.binomial(n, q2)
        pv = {f"s{i}": two_sided_p_value(two_proportion_z(int(c1[i]), n, int(c2[i]), n))
              for i in range(NS)}
        tot += len(benjamini_hochberg_rejections(pv, false_discovery_rate=Q))
    return tot/(NT*NS)

rng = np.random.default_rng(SEED)
prev = rng.uniform(0.05, 0.60, size=NS)
grid = [round(x,3) for x in np.arange(0.0, 0.26, 0.02)]
res = {}
for n in (100, 200, 500, 1000):
    row = []
    crit = None
    for a in grid:
        v = fdp(n, 0.10, 0.10+a, prev, np.random.default_rng(SEED+int(a*1000)))
        row.append({"asymmetry": a, "fdp": round(v,5)})
        if crit is None and v > Q:
            crit = a
    res[f"n{n}"] = {"curve": row, "critical_asymmetry": crit}
    print("n=%4d  临界不对称度 ≈ %s" % (n, crit if crit is not None else ">0.25"))

os.makedirs(OUT, exist_ok=True)
json.dump({"config":{"q":Q,"skills":NS,"trials":NT,"eps1":0.10,"delta":0.01,"seed":SEED},
           "results":res}, io.open(os.path.join(OUT,"fdr_threshold.json"),"w",encoding="utf-8"),
          ensure_ascii=False, indent=2)

L=[]; w=L.append
w("# A3b · 不对称度的临界阈值\n")
w("> 承接 A3：非对称抽取噪声会破坏 FDR 控制。**那么不对称到什么程度才出问题？**")
w("> 本文给出可操作的阈值。固定 ε₁=0.10，扫 ε₂−ε₁，找 FDP 首次超过名义 q=0.05 的点。\n")
w("## 临界不对称度\n")
w("| 每窗岗位数 | 临界 \|ε₂−ε₁\| | 含义 |")
w("|---:|---:|---|")
for n in (100,200,500,1000):
    c = res[f"n{n}"]["critical_asymmetry"]
    w(f"| {n} | **{c if c is not None else '> 0.25'}** | 两窗漏抽率差超过这个值，FDR 就失控 |")
w("")
w("## 完整曲线\n")
w("| 不对称度 | n=100 | n=200 | n=500 | n=1000 |")
w("|---:|---:|---:|---:|---:|")
for i,a in enumerate(grid):
    cells = " | ".join(f"{res[f'n{n}']['curve'][i]['fdp']:.4f}" for n in (100,200,500,1000))
    w(f"| {a:.2f} | {cells} |")
w("")
w("## 可操作的规则\n")
w("> **做时间窗比较前，先估计两窗的抽取漏抽率差。**")
w("> 若 \|ε₁−ε₂\| 超过上表对应样本量的临界值，**结果不可用**——")
w("> 无论统计量多显著。\n")
w("最安全的做法是**根本不让不对称出现**：两窗必须用同一模型、同一 prompt、同一 schema 版本抽取。")
w("这正是真实 JD 回放报告里「版本/模型 cohort 门禁不能取消」那句话的理论依据。\n")
w("**注意样本量方向**：临界阈值随 n **下降**。数据越多，对抽取一致性的要求越严格，")
w("而不是越宽松。这和通常「多搞点数据就稳了」的直觉相反。")
io.open(os.path.join(OUT,"fdr_threshold.md"),"w",encoding="utf-8").write("\n".join(L))
print("已写出:", os.path.join(OUT,"fdr_threshold.md"))
