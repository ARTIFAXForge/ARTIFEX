# -*- coding: utf-8 -*-
"""E35 · 探索性（看过 E21–E34 之后追加）：「要求几项技能」这类计数变量的溢价随尺子变多少。

很多研究用技能个数衡量岗位的技能密度。换厂商后每条招聘抽出的技能数从约 9 个降到约 7 个，计数的尺度变了。
验证池里三把尺子都读出等级的招聘，每把尺子各做两个回归：
  C1  M1 + 技能个数（每多一项）
  C2  M1 + 技能个数按本尺子标准化（每多一个标准差）
与基准尺子的配对差，标准误同 E21。
事先写下的预期：C1 的系数随尺子变（尺度不同），C2 变得少。读法：C2 的差值区间含 0 且不到基准系数的 10%，读作「按尺子标准化后可比」；否则读作「计数变量对尺子敏感」。
用法：python e35_skill_count.py --dry | --final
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

TAG = "e35_skill_count"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--final", action="store_true")
    a = ap.parse_args()
    elib.guard(TAG, a.final, a.dry)
    panel = sorted(elib.load_panel(), key=lambda r: r["record_id"])
    pool = [r for r in panel if r["in_pool"] and all(elib.lv4(r["r"].get(k)) is not None for k in e21.RULERS)]
    y, lvs, _, fes = e21.prep(pool, a.dry)
    counts = {m: np.array([float(r["r"][m]["n"]) for r in pool]) for m in e21.RULERS}
    res = {"tag": TAG, "dry": a.dry, "n": len(pool),
           "counts": {m: {"mean": round(float(c.mean()), 2), "sd": round(float(c.std(ddof=1)), 2)} for m, c in counts.items()}}
    for spec, transform in (("C1_raw", lambda c: c), ("C2_standardized", lambda c: (c - c.mean()) / c.std(ddof=1))):
        fits = {}
        for m in e21.RULERS:
            Z = elib.design(lvs[m], fes, transform(counts[m])[:, None])
            fits[m] = elib.fit(y, Z)
        k = fits["ds_jul"][0].shape[0]
        out = {"rulers": {m: {"count": elib.coef(f[0], f[1], 4), "senior_plus": elib.coef(f[0], f[1], 3)} for m, f in fits.items()}}
        b0, _, G0, _ = fits["ds_jul"]
        for m in ("glm53_pool", "b4_pool"):
            b, _, G, _ = fits[m]
            d = elib.dstat(b[4] - b0[4], elib.diff_se(G, 4, G0, 4, k))
            d["relative"] = round(abs(b[4] - b0[4]) / abs(b0[4]), 3) if b0[4] else None
            out["diff_" + m] = d
        res[spec] = out
    jp, mp = elib.out_paths(TAG, a.dry)
    elib.write_json(jp, res)
    N, f = epaths.RULER_NAMES, elib.fmt
    L = ["# E35 · 探索性：技能个数的溢价随尺子变多少\n", elib.banner(a.dry),
         f"> 由 `scripts/e35_skill_count.py` 生成。验证池 {res['n']:,} 条。看过 E21–E34 之后追加，探索性。控制同 M1（等级、城市、行业）。\n",
         "| 尺子 | 每条技能数：均值 | 标准差 |", "|---|---:|---:|"]
    L += [f"| {N[m]} | {v['mean']:.2f} | {v['sd']:.2f} |" for m, v in res["counts"].items()]
    for spec, lab in (("C1_raw", "每多一项技能"), ("C2_standardized", "每多一个标准差（按本尺子标准化）")):
        o = res[spec]
        L += ["", f"## {lab}\n", "| 尺子 | 技能个数的系数 | 「高级及以上」 |", "|---|---:|---:|"]
        L += [f"| {N[m]} | {f(v['count']['b'], 4, True)} ({f(v['count']['se'], 4)}) | {f(v['senior_plus']['b'], sign=True)} |" for m, v in o["rulers"].items()]
        for m in ("glm53_pool", "b4_pool"):
            d = o["diff_" + m]
            L.append(f"\n{N[m]} − 基准：{f(d['d'], 4, True)}，95% 区间 [{f(d['lo'], 4, True)}, {f(d['hi'], 4, True)}]，p = {elib.fmt_p(d['p'])}，占基准系数的 {100 * d['relative']:.0f}%。")
    elib.write_text(mp, "\n".join(L))
    print(f"{'预演' if a.dry else '正式'}结果已写出：{os.path.relpath(mp, epaths.ECON)}")
    if not a.dry:
        print("sha256", elib.sha256_file(jp), os.path.basename(jp))
        print("sha256", elib.sha256_file(mp), os.path.basename(mp))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
