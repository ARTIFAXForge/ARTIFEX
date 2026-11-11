# -*- coding: utf-8 -*-
"""E24 · 探索性（看过 E21、E22 之后追加）：差别是不是来自「等级的线划在哪」。

如果两把尺子对招聘的资历排序大体一致、只是把分界线划在不同的地方，那么按「在本尺子里排第几」换算的工资梯度
应该不随尺子变。做法：把每把尺子的四档等级换成 ridit 分数（低于这一档的占比 + 这一档占比的一半，取值 0 到 1），
回归 log 月薪 = ridit + 固定效应；另做「每升一档」的线性斜率。两把尺子的斜率之差用配对的联合三明治。
事先约定的读法：ridit 斜率之差的区间含 0 且不到 DeepSeek 斜率的 5%，就读作「差别主要来自分界线」；
否则读作「两把尺子在排序上也有和工资相关的分歧」。
验证池：DeepSeek 7 月存档、GLM-5.3、蒸馏 4B。盲标样本：人工、DeepSeek 7 月存档、GLM-5.3、GLM-5.3 补等级定义、蒸馏 4B（加权）。
用法：python e24_rank_gradient.py --dry | --final
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import e22_t5_blind as e22  # noqa: E402
import elib  # noqa: E402
import epaths  # noqa: E402

TAG = "e24_rank_gradient"
POOL = ("ds_jul", "glm53_pool", "b4_pool")
T5 = ("human", "ds_jul", "glm53_r1", "glm53_deflevel", "b4_r1")


def ridit(lv: np.ndarray) -> np.ndarray:
    share = np.array([(lv == k).mean() for k in range(4)])
    below = np.concatenate([[0.0], np.cumsum(share)[:-1]])
    return (below + share / 2.0)[lv]


def slopes(y, lvs: dict, fes: list, ref: str, w=None) -> dict:
    FE = [m for m in fes if m.shape[1]]
    out = {"n": int(len(y)), "ridit": {}, "step": {}, "corr_with_ref": {}}
    fits = {}
    for kind, f in (("ridit", ridit), ("step", lambda v: v.astype(float))):
        for m, lv in lvs.items():
            Z = np.column_stack([np.ones(len(y)), f(lv)] + FE)
            fits[(kind, m)] = elib.fit(y, Z, w)
        k = fits[(kind, ref)][0].shape[0]
        b0, _, G0, _ = fits[(kind, ref)]
        for m in lvs:
            b, s, G, r2 = fits[(kind, m)]
            out[kind][m] = {**elib.coef(b, s, 1), "r2": round(r2, 4)}
            if m != ref:
                out[kind][m]["diff_vs_ref"] = elib.dstat(b[1] - b0[1], elib.diff_se(G, 1, G0, 1, k))
                out[kind][m]["relative"] = round(abs(b[1] - b0[1]) / abs(b0[1]), 3) if b0[1] else None
    for m, lv in lvs.items():
        if m != ref:
            out["corr_with_ref"][m] = round(float(np.corrcoef(ridit(lvs[ref]), ridit(lv))[0, 1]), 3)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args()
    elib.guard(TAG, a.final, a.dry)
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    res = {"tag": TAG, "dry": a.dry}

    pool = [r for r in panel if r["in_pool"] and all(elib.lv4(r["r"].get(k)) is not None for k in POOL)]
    y = elib.outcome(np.array([r["y"] for r in pool], float), a.dry)
    fes = [elib.fe_matrix([r["city"] for r in pool], 30)[0], elib.fe_matrix([r["industry"] for r in pool], 5)[0]]
    res["pool"] = slopes(y, {m: np.array([elib.lv4(r["r"][m]) for r in pool]) for m in POOL}, fes, "ds_jul")

    sampled = [r for r in panel if r["in_t5"]]
    gold = [r for r in sampled if all(e22.lv_of(r, m) is not None for m in T5)]
    yg = elib.outcome(np.array([r["y"] for r in gold], float), a.dry)
    res["t5"] = slopes(yg, {m: np.array([e22.lv_of(r, m) for r in gold]) for m in T5}, e22.fes_of(gold), "human",
                       e22.weights(gold, sampled))

    jp, mp = elib.out_paths(TAG, a.dry)
    elib.write_json(jp, res)
    elib.write_text(mp, to_md(res))
    print(f"{'预演' if a.dry else '正式'}结果已写出：{os.path.relpath(mp, epaths.ECON)}")
    if not a.dry:
        print("sha256", elib.sha256_file(jp), os.path.basename(jp))
        print("sha256", elib.sha256_file(mp), os.path.basename(mp))
    return 0


def to_md(o: dict) -> str:
    N, f = epaths.RULER_NAMES, elib.fmt
    L = ["# E24 · 探索性：差别是不是来自「等级的线划在哪」\n", elib.banner(o["dry"]),
         "> 由 `scripts/e24_rank_gradient.py` 生成。看过 E21、E22 的结果之后追加，属于探索性分析。",
         "> ridit 斜率：从本尺子排序的最低端到最高端，log 月薪差多少；每档斜率：每升一档差多少。括号里是稳健标准误。\n"]
    for key, title, ref in (("pool", "验证池", "ds_jul"), ("t5", "盲标样本（加权）", "human")):
        b = o[key]
        L += [f"## {title}（{b['n']:,} 条；参照：{N[ref]}）\n",
              "| 尺子 | 与参照的排序相关 | ridit 斜率 | 差（尺子 − 参照） | 占参照斜率 | 每档斜率 | 差（尺子 − 参照） | 占参照斜率 |", "|---|---:|---:|---|---:|---:|---|---:|"]
        for m in b["ridit"]:
            r, s = b["ridit"][m], b["step"][m]
            if m == ref:
                L.append(f"| {N[m]} | — | {f(r['b'], sign=True)} ({f(r['se'])}) | — | — | {f(s['b'], sign=True)} ({f(s['se'])}) | — | — |")
            else:
                dr, ds = r["diff_vs_ref"], s["diff_vs_ref"]
                L.append(f"| {N[m]} | {f(b['corr_with_ref'][m])} | {f(r['b'], sign=True)} ({f(r['se'])}) | {f(dr['d'], sign=True)} [{f(dr['lo'], sign=True)}, {f(dr['hi'], sign=True)}] | {100 * r['relative']:.0f}% | "
                         f"{f(s['b'], sign=True)} ({f(s['se'])}) | {f(ds['d'], sign=True)} [{f(ds['lo'], sign=True)}, {f(ds['hi'], sign=True)}] | {100 * s['relative']:.0f}% |")
        L.append("")
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())
