# -*- coding: utf-8 -*-
"""E39 · 探索性（看过 E21–E38 之后追加）：资历作控制变量时，换尺子会不会传导到别的系数。

很多研究里资历只是控制变量，关心的是别的系数。这里关心的变量是不经过任何模型的：原文写明的学历要求和经验年限（正则提取）。
验证池里三把尺子都读出等级的招聘，每把尺子各做一遍：
  log 月薪 = 尺子的等级 + 学历要求（高中及以下、本科、硕士及以上、未写明；基准大专）
            + 经验年限（0 年、3–4 年、5 年及以上、未写明；基准 1–2 年）+ 城市、行业固定效应
比较学历和年限的系数在尺子之间的配对差（标准误同 E21），另做一个不控制等级的回归作参照。
事先写下的读法：某个系数的配对差区间不含 0、且至少占基准系数的 10%，就说它「受控制变量的测量影响」。
用法：python e39_control_propagation.py --dry | --final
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

TAG = "e39_control_propagation"
EDU = (("edu_le_highschool", "高中及以下", lambda v: v is not None and v <= 2), ("edu_bachelor", "本科", lambda v: v == 4),
       ("edu_master_plus", "硕士及以上", lambda v: v is not None and v >= 5), ("edu_missing", "学历未写明", lambda v: v is None))
EXP = (("exp_0", "0 年", lambda v: v == 0), ("exp_3_4", "3–4 年", lambda v: v is not None and 3 <= v <= 4),
       ("exp_5_plus", "5 年及以上", lambda v: v is not None and v >= 5), ("exp_missing", "年限未写明", lambda v: v is None))
KEYS = EDU + EXP


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args()
    elib.guard(TAG, a.final, a.dry)
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    pool = [r for r in panel if r["in_pool"] and all(elib.lv4(r["r"].get(k)) is not None for k in e21.RULERS)]
    y, lvs, _, fes = e21.prep(pool, a.dry)
    X = np.column_stack([[1.0 if f(r["edu_req"] if k.startswith("edu") else r["exp_years_min"]) else 0.0 for r in pool] for k, _, f in KEYS])
    FE = [m for m in fes if m.shape[1]]
    res = {"tag": TAG, "dry": a.dry, "n": len(pool), "shares": {k: round(float(X[:, j].mean()), 4) for j, (k, _, _) in enumerate(KEYS)}}
    # 不控制等级的参照
    Z0 = np.column_stack([np.ones(len(y)), X] + FE)
    b0, s0, _, r20 = elib.fit(y, Z0)
    res["no_level_control"] = {"r2": round(r20, 4), **{k: elib.coef(b0, s0, 1 + j) for j, (k, _, _) in enumerate(KEYS)}}
    fits = {}
    for m in e21.RULERS:
        Z = np.column_stack([np.ones(len(y)), elib.level_matrix(lvs[m]), X] + FE)
        fits[m] = elib.fit(y, Z)
    k_ = Z.shape[1]
    res["rulers"] = {m: {"r2": round(f[3], 4), **{k: elib.coef(f[0], f[1], 4 + j) for j, (k, _, _) in enumerate(KEYS)}} for m, f in fits.items()}
    bb, _, Gb, _ = fits["ds_jul"]
    res["diff"] = {}
    for m in ("glm53_pool", "b4_pool"):
        b, _, G, _ = fits[m]
        out = {}
        for j, (k, _, _) in enumerate(KEYS):
            jj = 4 + j
            d = elib.dstat(b[jj] - bb[jj], elib.diff_se(G, jj, Gb, jj, k_))
            d["relative"] = round(abs(b[jj] - bb[jj]) / abs(bb[jj]), 3) if bb[jj] else None
            d["affected"] = bool(d["relative"] is not None and d["relative"] >= 0.10 and (d["lo"] > 0 or d["hi"] < 0))
            out[k] = d
        res["diff"][m] = out
    jp, mp = elib.out_paths(TAG, a.dry)
    elib.write_json(jp, res)
    N, f = epaths.RULER_NAMES, elib.fmt
    L = ["# E39 · 探索性：资历作控制变量时，换尺子会不会传导到别的系数\n", elib.banner(a.dry),
         f"> 由 `scripts/e39_control_propagation.py` 生成。验证池 {res['n']:,} 条。看过 E21–E38 之后追加，探索性。学历的基准是大专，年限的基准是 1–2 年；都控制城市、行业固定效应。\n",
         "| 变量（占比） | 不控制等级 | " + " | ".join(f"控制 {N[m]} 的等级" for m in e21.RULERS) + " | GLM-5.3 − DeepSeek | 4B − DeepSeek |",
         "|---|---:|" + "---:|" * len(e21.RULERS) + "---|---|"]
    for k, lab, _ in KEYS:
        nl = res["no_level_control"][k]
        cells = [f"{f(res['rulers'][m][k]['b'], sign=True)} ({f(res['rulers'][m][k]['se'])})" for m in e21.RULERS]
        dg, db = res["diff"]["glm53_pool"][k], res["diff"]["b4_pool"][k]
        mark = lambda d: "（受影响）" if d["affected"] else ""
        L.append(f"| {lab}（{100 * res['shares'][k]:.1f}%） | {f(nl['b'], sign=True)} ({f(nl['se'])}) | " + " | ".join(cells)
                 + f" | {f(dg['d'], sign=True)} [{f(dg['lo'], sign=True)}, {f(dg['hi'], sign=True)}]{mark(dg)} | {f(db['d'], sign=True)} [{f(db['lo'], sign=True)}, {f(db['hi'], sign=True)}]{mark(db)} |")
    L += ["", f"R²：不控制等级 {f(res['no_level_control']['r2'])}；" + "；".join(f"{N[m]} {f(res['rulers'][m]['r2'])}" for m in e21.RULERS) + "。",
          "", "「受影响」= 配对差的区间不含 0，且至少占基准（控制 DeepSeek 等级时）系数的 10%。学历和年限由正则提取，待人工抽检。"]
    elib.write_text(mp, "\n".join(L))
    print(f"{'预演' if a.dry else '正式'}结果已写出：{os.path.relpath(mp, epaths.ECON)}")
    if not a.dry:
        print("sha256", elib.sha256_file(jp), os.path.basename(jp))
        print("sha256", elib.sha256_file(mp), os.path.basename(mp))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
