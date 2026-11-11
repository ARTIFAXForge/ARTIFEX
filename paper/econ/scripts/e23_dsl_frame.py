# -*- coding: utf-8 -*-
"""E23 · 用少量盲标校正：在 T5 的抽样框内，三把尺子校正前后的等级溢价（描述性，不设检验）。

总体：T5 抽样框里带工资的招聘。T5 是从这个框里按行业分层、按已知概率抽出的，所以设计型校正在这个总体上成立；
抽样框是按确定的规则从语料里选出来的，不是随机子集，结果不能直接推到全部招聘。
每把尺子在框内每条招聘上都有读数：没被抽中的用验证池上的读数，被抽中的用 T5 上的读数（同一模型、同一流程）。
估计（实现见 mecorr.py）：
  不校正      用尺子的等级直接做 OLS
  PPI 式      设计型矩校正，ẑ 直接用尺子的等级
  DSL 式      设计型矩校正，ẑ 用交叉拟合的 P(人工等级 | 尺子等级, 原文年限分层)
  只用盲标    只在盲标样本上用人工等级做加权 OLS
模型同 E22：等级 + 行业固定效应（不足 5 条并类）+ 城市组。
用法：python e23_dsl_frame.py --dry | --final
"""
from __future__ import annotations

import argparse
import collections
import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import elib  # noqa: E402
import epaths  # noqa: E402
import mecorr  # noqa: E402

TAG = "e23_dsl_frame"
FAMS = {"ds_jul": ("ds_jul", "ds_jul"), "glm53": ("glm53_pool", "glm53_r1"), "b4": ("b4_pool", "b4_r1")}   # (没被抽中, 被抽中)
FAM_CN = {"ds_jul": "DeepSeek（7 月存档）", "glm53": "GLM-5.3", "b4": "蒸馏 4B"}
SEED = 20261112


def fam_lv(r, fam):
    return elib.lv4(r["r"].get(FAMS[fam][1] if r["in_t5"] else FAMS[fam][0]))


def human_lv(r):
    h = r.get("human") or []
    return elib.lv4(h[0]) if h else None


def stratum(v) -> int:
    return 0 if v is None else 1 if v <= 2 else 2


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args()
    elib.guard(TAG, a.final, a.dry)
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    frame = [r for r in panel if r["in_t5_frame"] and all(fam_lv(r, f) is not None for f in FAMS)]
    sampled = [r for r in frame if r["in_t5"]]
    tot = collections.Counter(r["industry"] for r in sampled)
    ok = collections.Counter(r["industry"] for r in sampled if human_lv(r) is not None)

    N = len(frame)
    y = elib.outcome(np.array([r["y"] for r in frame], float), a.dry)
    R = np.array([1 if (r["in_t5"] and human_lv(r) is not None) else 0 for r in frame])
    pi = np.array([r["pi_t5"] * (ok[r["industry"]] / tot[r["industry"]] if tot[r["industry"]] and ok[r["industry"]] else 1.0)
                   if r["pi_t5"] > 0 else 1.0 for r in frame])
    fes = [elib.fe_matrix([r["industry"] for r in frame], 5)[0], elib.fe_matrix([elib.city_group(r["city"]) for r in frame], 5)[0]]
    FE = np.column_stack([m for m in fes if m.shape[1]])
    H = np.array([human_lv(r) if R[i] else 1 for i, r in enumerate(frame)])
    Zt = np.column_stack([np.ones(N), elib.level_matrix(H), FE])
    S = np.array([stratum(r["exp_years_min"]) for r in frame])

    res = {"tag": TAG, "dry": a.dry, "N_frame": N, "n_gold": int(R.sum()), "n_sampled": len(sampled), "rulers": {}}
    g = np.flatnonzero(R == 1)
    w = 1.0 / pi[g]
    bg, sg, _, _ = elib.fit(y[g], Zt[g], w / w.mean())
    res["gold_only"] = {c: elib.coef(bg, sg, j) for j, c in enumerate(elib.LV_COLS, 1)}
    for fam in FAMS:
        M = np.array([fam_lv(r, fam) for r in frame])
        Zm = np.column_stack([np.ones(N), elib.level_matrix(M), FE])
        out = {}
        b, s, _, _ = elib.fit(y, Zm)
        out["naive"] = {c: elib.coef(b, s, j) for j, c in enumerate(elib.LV_COLS, 1)}
        for name in ("ppi", "dsl"):
            try:
                if name == "ppi":
                    Zh = Zm
                else:
                    P = mecorr.crossfit_probs(M, S, H, R, pi, 4, folds=5, alpha=1.0, seed=SEED)
                    Zh = np.column_stack([np.ones(N), P[:, [0, 2, 3]], FE])
                b, s = mecorr.design_corrected(y, Zh, Zt, R, pi)
                out[name] = {c: elib.coef(b, s, j) for j, c in enumerate(elib.LV_COLS, 1)}
            except np.linalg.LinAlgError:
                out[name] = None
        xs, ys = H[g], M[g]
        out["agreement_with_human"] = round(float(np.mean(xs == ys)), 3)
        res["rulers"][fam] = out
    for c in ("intermediate", "senior_plus"):
        res["spread_" + c] = {k: (round(max(v[k][c]["b"] for v in res["rulers"].values()) - min(v[k][c]["b"] for v in res["rulers"].values()), 4)
                                  if all(v[k] for v in res["rulers"].values()) else None) for k in ("naive", "ppi", "dsl")}

    jp, mp = elib.out_paths(TAG, a.dry)
    elib.write_json(jp, res)
    elib.write_text(mp, to_md(res))
    print(f"{'预演' if a.dry else '正式'}结果已写出：{os.path.relpath(mp, epaths.ECON)}")
    if not a.dry:
        print("sha256", elib.sha256_file(jp), os.path.basename(jp))
        print("sha256", elib.sha256_file(mp), os.path.basename(mp))
    return 0


def cell(v) -> str:
    return "—" if not v else f"{elib.fmt(v['b'], sign=True)} ({elib.fmt(v['se'])})"


def to_md(o: dict) -> str:
    L = ["# E23 · 用少量盲标校正：三把尺子校正前后的等级溢价\n", elib.banner(o["dry"]),
         f"> 由 `scripts/e23_dsl_frame.py` 生成。总体：T5 抽样框里带工资的 {o['N_frame']} 条招聘；盲标 {o['n_gold']} 条（抽中 {o['n_sampled']} 条）。",
         "> 系数是相对「初级」的对数点；括号里是标准误。描述性结果，不设检验。\n"]
    for c, cn in (("intermediate", "中级"), ("senior_plus", "高级及以上")):
        L += [f"## 「{cn}」的溢价\n", "| 尺子 | 与人工一致率 | 不校正 | PPI 式校正 | DSL 式校正 |", "|---|---:|---:|---:|---:|"]
        for fam, v in o["rulers"].items():
            L.append(f"| {FAM_CN[fam]} | {elib.fmt(v['agreement_with_human'])} | {cell(v['naive'][c])} | {cell(v['ppi'][c] if v['ppi'] else None)} | {cell(v['dsl'][c] if v['dsl'] else None)} |")
        sp = o["spread_" + c]
        L += [f"| 三把尺子之间的极差 | | {elib.fmt(sp['naive'])} | {elib.fmt(sp['ppi'])} | {elib.fmt(sp['dsl'])} |",
              f"| 只用盲标（人工等级，{o['n_gold']} 条） | | {cell(o['gold_only'][c])} | | |", ""]
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())
